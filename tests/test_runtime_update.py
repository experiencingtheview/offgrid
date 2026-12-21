"""Focused tests for runtime update planning, locking and recovery."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from offgrid import (
    cli,
    easy,
    install_manifest,
    install_transaction,
    replacement,
    runtime_identity,
    runtime_update,
)
from offgrid.fullbundle import platform_key


def test_platform() -> str:
    os_name, arch = platform_key()
    return f"{os_name}-{arch}"


def make_runtime(
    root: Path,
    *,
    version: str,
    source_release: str = "",
    platform: str | None = None,
) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    binary = root / "llama-server"
    binary.write_bytes(b"fake llama server")
    binary.chmod(0o755)
    (root / "LICENSE").write_text("llama.cpp\n", encoding="utf-8")
    fingerprint = runtime_identity.build_fingerprint(
        root,
        kind="llama",
        platform=platform or test_platform(),
        version=version,
        source_release=source_release,
        created="2026-01-01T00:00:00Z",
        installation_id=f"install-{version}",
    )
    runtime_identity.write_fingerprint(root, fingerprint)
    return fingerprint


class RuntimeUpdatePlannerTests(unittest.TestCase):
    def test_same_tree_with_different_provenance_is_a_noop_not_a_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            current = root / "runtime" / "llama"
            candidate = Path(tmp) / "candidate"
            old_fp = make_runtime(current, version="1.0", source_release="old")
            new_fp = make_runtime(candidate, version="1.0", source_release="new")
            self.assertNotEqual(old_fp["runtime_id"], new_fp["runtime_id"])
            plan = runtime_update.plan_runtime_update(
                root,
                "llama",
                candidate,
                platform=test_platform(),
                free_bytes=1024 * 1024 * 1024,
                active_server=False,
            )
            self.assertTrue(plan["allowed"], plan)
            self.assertTrue(plan["noop"], plan)

    def test_active_server_checker_blocks_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            make_runtime(root / "runtime" / "llama", version="1.0")
            candidate = Path(tmp) / "candidate"
            make_runtime(candidate, version="2.0")

            busy = runtime_update.plan_runtime_update(
                root,
                "llama",
                candidate,
                platform=test_platform(),
                free_bytes=1024 * 1024 * 1024,
                server_checker=lambda _path: True,
            )
            self.assertFalse(busy["allowed"])
            self.assertIn("active_server", busy["blocked_codes"])

            def broken(_path):
                raise RuntimeError("checker failed")

            failed = runtime_update.plan_runtime_update(
                root,
                "llama",
                candidate,
                platform=test_platform(),
                free_bytes=1024 * 1024 * 1024,
                server_checker=broken,
            )
            self.assertFalse(failed["allowed"])
            self.assertIn("active_server", failed["blocked_codes"])

            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.rollback_runtime(
                    root,
                    "llama",
                    platform=test_platform(),
                    server_checker=broken,
                )
            self.assertEqual(caught.exception.code, "active_server")


class RuntimeUpdateInstallTests(unittest.TestCase):
    def test_easy_setup_lock_blocks_runtime_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            make_runtime(root / "runtime" / "llama", version="1.0")
            candidate = Path(tmp) / "candidate"
            make_runtime(candidate, version="2.0")
            guard = easy.InstallLock(easy.install_lock_path(root))
            self.assertTrue(guard.acquire())
            try:
                with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                    runtime_update.install_runtime_tree(
                        root,
                        "llama",
                        candidate,
                        platform=test_platform(),
                        health_checker=lambda _path: True,
                    )
            finally:
                guard.release()
            self.assertEqual(caught.exception.code, "install_busy")
            self.assertEqual(
                runtime_identity.read_fingerprint(root / "runtime" / "llama")[
                    "version"
                ],
                "1.0",
            )

    def test_final_health_failure_restores_current_and_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            runtime_root = root / "runtime"
            current_fp = make_runtime(runtime_root / "llama", version="1.0")
            previous_fp = make_runtime(runtime_root / "llama.previous", version="0.5")
            candidate = Path(tmp) / "candidate"
            candidate_fp = make_runtime(candidate, version="2.0")
            calls = {"count": 0}

            def health(_path):
                calls["count"] += 1
                return calls["count"] == 1

            with self.assertRaisesRegex(
                runtime_update.RuntimeUpdateError, "was rolled back"
            ):
                runtime_update.install_runtime_tree(
                    root,
                    "llama",
                    candidate,
                    platform=test_platform(),
                    health_checker=health,
                )
            self.assertEqual(
                runtime_identity.read_fingerprint(runtime_root / "llama")[
                    "runtime_id"
                ],
                current_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(runtime_root / "llama.previous")[
                    "runtime_id"
                ],
                previous_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(runtime_root / "llama.failed")[
                    "runtime_id"
                ],
                candidate_fp["runtime_id"],
            )

    def test_durable_marker_rolls_back_activated_candidate_and_generations(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_root = Path(tmp) / "app" / "runtime"
            current = runtime_root / "llama"
            previous = runtime_root / "llama.previous"
            failed = runtime_root / "llama.failed"
            candidate_fp = make_runtime(current, version="2.0")
            old_fp = make_runtime(previous, version="1.0")
            token = "a" * 32
            retired = runtime_root / f".runtime-retired-llama-previous-{token}"
            old_previous_fp = make_runtime(retired, version="0.5")
            orphan = runtime_root / f".runtime-stage-llama-{token}"
            orphan.mkdir(parents=True)
            marker = {
                "kind": "llama",
                "token": token,
                "phase": "activating",
                "had_current": True,
                "repair": False,
                "candidate_runtime_id": candidate_fp["runtime_id"],
                "old_current_runtime_id": old_fp["runtime_id"],
            }
            marker_path = runtime_update._swap_marker_path(runtime_root, "llama")
            runtime_update._write_swap_marker(marker_path, marker)

            recovered = runtime_update._recover_interrupted_runtime(
                runtime_root,
                "llama",
                current,
                previous,
                recover_current=True,
            )
            self.assertTrue(recovered)
            self.assertFalse(marker_path.exists())
            self.assertFalse(orphan.exists())
            self.assertEqual(
                runtime_identity.read_fingerprint(current)["runtime_id"],
                old_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(previous)["runtime_id"],
                old_previous_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(failed)["runtime_id"],
                candidate_fp["runtime_id"],
            )

    def test_durable_marker_restores_prepared_partial_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_root = Path(tmp) / "app" / "runtime"
            current = runtime_root / "llama"
            previous = runtime_root / "llama.previous"
            token = "b" * 32
            old_fp = make_runtime(previous, version="1.0")
            retired = runtime_root / f".runtime-retired-llama-previous-{token}"
            old_previous_fp = make_runtime(retired, version="0.5")
            marker = {
                "kind": "llama",
                "token": token,
                "phase": "prepared",
                "had_current": True,
                "repair": False,
                "candidate_runtime_id": "c" * 64,
                "old_current_runtime_id": old_fp["runtime_id"],
            }
            marker_path = runtime_update._swap_marker_path(runtime_root, "llama")
            runtime_update._write_swap_marker(marker_path, marker)

            self.assertTrue(
                runtime_update._recover_interrupted_runtime(
                    runtime_root,
                    "llama",
                    current,
                    previous,
                    recover_current=True,
                )
            )
            self.assertFalse(marker_path.exists())
            self.assertEqual(
                runtime_identity.read_fingerprint(current)["runtime_id"],
                old_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(previous)["runtime_id"],
                old_previous_fp["runtime_id"],
            )

    def test_recovery_before_same_candidate_install_runs_health_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runtime_root = base / "app" / "runtime"
            current = runtime_root / "llama"
            previous = runtime_root / "llama.previous"
            candidate_fp = make_runtime(current, version="2.0")
            old_fp = make_runtime(previous, version="1.0")
            candidate = base / "candidate"
            staged_fp = make_runtime(candidate, version="2.0")
            self.assertEqual(candidate_fp["runtime_id"], staged_fp["runtime_id"])
            token = "e" * 32
            marker_path = runtime_update._swap_marker_path(runtime_root, "llama")
            runtime_update._write_swap_marker(
                marker_path,
                {
                    "kind": "llama",
                    "token": token,
                    "phase": "activating",
                    "had_current": True,
                    "repair": False,
                    "candidate_runtime_id": candidate_fp["runtime_id"],
                    "old_current_runtime_id": old_fp["runtime_id"],
                },
            )
            calls = {"health": 0}

            def health(_path):
                calls["health"] += 1
                return True

            result = runtime_update.install_runtime_tree(
                base / "app",
                "llama",
                candidate,
                platform=test_platform(),
                health_checker=health,
            )
            self.assertTrue(result["changed"])
            self.assertGreaterEqual(calls["health"], 2)
            self.assertFalse(marker_path.exists())
            self.assertEqual(
                runtime_identity.read_fingerprint(current)["runtime_id"],
                staged_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(previous)["runtime_id"],
                old_fp["runtime_id"],
            )

    def test_interrupted_swap_is_recovered_before_updating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            runtime_root = root / "runtime"
            previous = runtime_root / "llama.previous"
            old_fp = make_runtime(previous, version="1.0")
            retired = runtime_root / ".runtime-retired-llama-previous-old"
            make_runtime(retired, version="0.5")
            stage = runtime_root / ".runtime-stage-llama-old"
            stage.mkdir(parents=True)
            (stage / "orphan.txt").write_text("old stage", encoding="utf-8")
            candidate = Path(tmp) / "candidate"
            new_fp = make_runtime(candidate, version="2.0")

            result = runtime_update.install_runtime_tree(
                root,
                "llama",
                candidate,
                platform=test_platform(),
                health_checker=lambda _path: True,
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["changed"])
            self.assertEqual(
                runtime_identity.read_fingerprint(runtime_root / "llama")[
                    "runtime_id"
                ],
                new_fp["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(previous)["runtime_id"],
                old_fp["runtime_id"],
            )
            self.assertEqual(list(runtime_root.glob(".runtime-stage-*")), [])
            self.assertEqual(list(runtime_root.glob(".runtime-retired-*")), [])


class RuntimeUpdateCliTests(unittest.TestCase):
    def _run(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_cli_install_status_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "app"
            workspace = base / "workspace"
            workspace.mkdir()
            old_fp = make_runtime(root / "runtime" / "llama", version="1.0")
            candidate = base / "candidate"
            new_fp = make_runtime(candidate, version="2.0")
            with mock.patch(
                "offgrid.cli._runtime_cli_server_busy", return_value=False
            ), mock.patch("offgrid.runtime_update._default_health_check"):
                code, out, err = self._run(
                    [
                        "runtime",
                        "install",
                        "llama",
                        str(candidate),
                        "--root",
                        str(root),
                        "--workspace",
                        str(workspace),
                        "--apply",
                        "--json",
                    ]
                )
                self.assertEqual(code, 0, err)
                installed = json.loads(out)
                self.assertTrue(installed["ok"])
                self.assertEqual(
                    runtime_identity.read_fingerprint(root / "runtime" / "llama")[
                        "runtime_id"
                    ],
                    new_fp["runtime_id"],
                )
                code, out, err = self._run(
                    [
                        "runtime",
                        "status",
                        "llama",
                        "--root",
                        str(root),
                        "--workspace",
                        str(workspace),
                        "--json",
                    ]
                )
                self.assertEqual(code, 0, err)
                status = json.loads(out)
                self.assertEqual(status["pending_swaps"], [])
                self.assertEqual(
                    status["runtimes"]["llama"]["current"]["version"], "2.0"
                )
                self.assertTrue(status["runtimes"]["llama"]["rollback_available"])
                code, out, err = self._run(
                    [
                        "runtime",
                        "rollback",
                        "llama",
                        "--root",
                        str(root),
                        "--workspace",
                        str(workspace),
                        "--json",
                    ]
                )
                self.assertEqual(code, 0, err)
                rolled = json.loads(out)
                self.assertTrue(rolled["rolled_back"])
                self.assertEqual(
                    runtime_identity.read_fingerprint(root / "runtime" / "llama")[
                        "runtime_id"
                    ],
                    old_fp["runtime_id"],
                )

    def test_cli_control_port_blocks_runtime_check_and_marker_warns(self):
        class FakeConfig:
            def resolved_endpoints(self):
                return []

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "app"
            runtime_root = root / "runtime"
            workspace = base / "workspace"
            workspace.mkdir()
            old_fp = make_runtime(runtime_root / "llama", version="1.0")
            candidate = base / "candidate"
            make_runtime(candidate, version="2.0")
            with mock.patch(
                "offgrid.config.load_config", return_value=FakeConfig()
            ), mock.patch("offgrid.easy._probe", return_value=(False, "")), mock.patch(
                "offgrid.cli.socket.create_connection",
                side_effect=[OSError("closed"), mock.MagicMock()],
            ):
                code, out, err = self._run(
                    [
                        "runtime",
                        "check",
                        "llama",
                        str(candidate),
                        "--root",
                        str(root),
                        "--workspace",
                        str(workspace),
                        "--json",
                    ]
                )
            self.assertEqual(code, 1, err)
            plan = json.loads(out)
            self.assertIn("active_server", plan["blocked_codes"])

            token = "d" * 32
            marker_path = runtime_update._swap_marker_path(runtime_root, "llama")
            runtime_update._write_swap_marker(
                marker_path,
                {
                    "kind": "llama",
                    "token": token,
                    "phase": "prepared",
                    "had_current": True,
                    "repair": False,
                    "candidate_runtime_id": "c" * 64,
                    "old_current_runtime_id": old_fp["runtime_id"],
                },
            )
            code, out, err = self._run(
                [
                    "runtime",
                    "status",
                    "llama",
                    "--root",
                    str(root),
                    "--workspace",
                    str(workspace),
                    "--json",
                ]
            )
            self.assertEqual(code, 1, err)
            self.assertEqual(json.loads(out)["pending_swaps"], ["llama"])


def make_python_runtime(root: Path, *, version: str) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    if test_platform().startswith("windows"):
        binary = root / "python.exe"
    else:
        binary = root / "bin" / "python3"
        binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_bytes(f"fake python {version}".encode("utf-8"))
    binary.chmod(0o755)
    (root / "LICENSE.txt").write_text("python\n", encoding="utf-8")
    fingerprint = runtime_identity.build_fingerprint(
        root,
        kind="python",
        platform=test_platform(),
        version=version,
        created="2026-01-01T00:00:00Z",
        installation_id=f"python-{version}",
    )
    runtime_identity.write_fingerprint(root, fingerprint)
    return fingerprint


def make_app_bundle(
    root: Path,
    *,
    marker: str = "v1",
    version: str = "1.0.0",
    config_json: str = '{"offline": true}\n',
    models: dict | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    package = root / "offgrid"
    package.mkdir()
    (package / "__init__.py").write_bytes(b'__version__ = "0.1.0"\n')
    (package / "cli.py").write_bytes(f"# source {marker}\n".encode("utf-8"))
    (package / "__main__.py").write_bytes(b"print('offgrid 0.1.0')\n")
    (root / "launch").mkdir()
    (root / "launch" / "offgrid.sh").write_bytes(b"#!/bin/sh\n")
    for launcher in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat"):
        (root / launcher).write_bytes(b"#!/bin/sh\n")
    (root / "config.json").write_bytes(config_json.encode("utf-8"))
    for name, data in (models or {}).items():
        model_dir = root / "models"
        model_dir.mkdir(exist_ok=True)
        (model_dir / name).write_bytes(data)
    manifest = install_manifest.build_manifest(
        root,
        artifact_kind="full",
        platform="any",
        version=version,
    )
    install_manifest.write_manifest(root, manifest)
    return root


def make_runtime_zip(
    path: Path,
    *,
    kind: str = "llama",
    version: str = "2.0",
    members: dict | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if members is None:
        if kind == "python":
            members = {"python/bin/python3": f"fake python {version}".encode()}
        else:
            members = {"llama-server": f"fake llama {version}".encode()}
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def _can_create_symlinks() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target"
        target.mkdir()
        try:
            os.symlink(target, Path(tmp) / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
    return True


class ReplacementHelperTests(unittest.TestCase):
    def test_replace_tree_health_failure_restores_and_keeps_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "new"
            source.mkdir()
            (source / "marker.txt").write_text("new", encoding="utf-8")
            destination = root / "runtime" / "llama"
            destination.mkdir(parents=True)
            (destination / "marker.txt").write_text("old", encoding="utf-8")
            with self.assertRaises(replacement.ReplacementError) as caught:
                replacement.replace_tree(
                    source,
                    destination,
                    health_checker=lambda _path: False,
                )
            self.assertEqual(caught.exception.stage, "health")
            self.assertEqual(
                (destination / "marker.txt").read_text(encoding="utf-8"), "old"
            )
            failed = destination.with_name("llama.failed")
            self.assertEqual(
                (failed / "marker.txt").read_text(encoding="utf-8"), "new"
            )
            self.assertFalse(destination.with_name("llama.old").exists())

    def test_replace_tree_reports_backup_cleanup_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "new"
            source.mkdir()
            (source / "marker.txt").write_text("new", encoding="utf-8")
            destination = root / "runtime" / "llama"
            destination.mkdir(parents=True)
            (destination / "marker.txt").write_text("old", encoding="utf-8")

            def refuse(path):
                if Path(path).name == "llama.old":
                    return False
                return replacement.remove_tree(path)

            result = replacement.replace_tree(
                source, destination, remover=refuse
            )
            self.assertTrue(result["had_destination"])
            self.assertFalse(result["backup_removed"])
            self.assertEqual(
                (destination / "marker.txt").read_text(encoding="utf-8"), "new"
            )
            self.assertTrue(destination.with_name("llama.old").is_dir())

    @unittest.skipUnless(_can_create_symlinks(), "symlinks are not available")
    def test_replace_tree_refuses_linked_source_and_remove_does_not_follow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            (outside / "keep.txt").write_text("keep", encoding="utf-8")
            link = root / "link"
            os.symlink(outside, link, target_is_directory=True)
            destination = root / "runtime" / "llama"
            with self.assertRaises(replacement.ReplacementError) as caught:
                replacement.replace_tree(link, destination)
            self.assertEqual(caught.exception.stage, "validate")
            self.assertFalse(destination.exists())
            self.assertTrue(replacement.remove_tree(link))
            self.assertFalse(link.exists())
            self.assertEqual(
                (outside / "keep.txt").read_text(encoding="utf-8"), "keep"
            )


class RuntimeDownloadTests(unittest.TestCase):
    def _downloader(self, archive: Path):
        def fake(url, destination, expected, timeout=None, progress=None):
            shutil.copyfile(archive, destination)
            return destination

        return fake

    def test_download_requires_sha_and_refuses_wrong_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = make_runtime_zip(base / "runtime.zip", version="2.0")
            digest = runtime_identity.sha256_file(archive)
            destination = base / "candidate"
            for bad in ("", "abc", "z" * 64):
                with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                    runtime_update.download_runtime_candidate(
                        "llama",
                        "https://example.invalid/runtime.zip",
                        destination,
                        bad,
                        version="2.0",
                        downloader=self._downloader(archive),
                    )
                self.assertEqual(caught.exception.code, "invalid_sha256")
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.download_runtime_candidate(
                    "llama",
                    "https://example.invalid/runtime.zip",
                    destination,
                    "0" * 64,
                    version="2.0",
                    downloader=self._downloader(archive),
                )
            self.assertEqual(caught.exception.code, "checksum_failed")
            self.assertFalse(destination.exists())
            self.assertEqual(list(base.glob(".runtime-download-*")), [])
            self.assertNotEqual(digest, "0" * 64)

    def test_download_verifies_candidate_and_apply_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = make_runtime_zip(base / "llama.zip", version="2.0")
            digest = runtime_identity.sha256_file(archive)
            destination = base / "candidate"
            result = runtime_update.download_runtime_candidate(
                "llama",
                "https://example.invalid/llama.zip",
                destination,
                digest,
                version="2.0",
                platform=test_platform(),
                downloader=self._downloader(archive),
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["verified"])
            self.assertFalse(result["installed"])
            fingerprint = runtime_identity.read_fingerprint(destination)
            self.assertEqual(fingerprint["version"], "2.0")
            self.assertEqual(fingerprint["archive_sha256"], digest)
            self.assertTrue(
                runtime_identity.inspect_runtime(
                    destination, "llama", full=True
                ).verified
            )

            root = base / "app"
            make_runtime(root / "runtime" / "llama", version="1.0")
            applied_dest = base / "applied"
            applied = runtime_update.download_runtime_candidate(
                "llama",
                "https://example.invalid/llama.zip",
                applied_dest,
                digest,
                version="2.0",
                platform=test_platform(),
                downloader=self._downloader(archive),
                apply=True,
                root=root,
                active_server=False,
                health_checker=lambda _path: True,
            )
            self.assertTrue(applied["installed"])
            self.assertTrue(applied["applied"])
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    root / "runtime" / "llama"
                )["version"],
                "2.0",
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    root / "runtime" / "llama.previous"
                )["version"],
                "1.0",
            )

    def test_download_python_layout_and_unsafe_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            python_zip = make_runtime_zip(
                base / "python.zip", kind="python", version="3.10.0"
            )
            destination = base / "python-candidate"
            result = runtime_update.download_runtime_candidate(
                "python",
                "https://example.invalid/python.zip",
                destination,
                runtime_identity.sha256_file(python_zip),
                version="3.10.0",
                platform=test_platform(),
                downloader=self._downloader(python_zip),
            )
            self.assertTrue(result["verified"])
            self.assertEqual(
                runtime_identity.read_fingerprint(destination)["kind"], "python"
            )

            unsafe = make_runtime_zip(
                base / "unsafe.zip",
                members={
                    "llama-server": b"fake",
                    "../escape.txt": b"bad",
                },
            )
            target = base / "unsafe-candidate"
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.download_runtime_candidate(
                    "llama",
                    "https://example.invalid/unsafe.zip",
                    target,
                    runtime_identity.sha256_file(unsafe),
                    version="2.0",
                    platform=test_platform(),
                    downloader=self._downloader(unsafe),
                )
            self.assertEqual(caught.exception.code, "extract_failed")
            self.assertFalse(target.exists())
            self.assertFalse((base / "escape.txt").exists())

            empty = make_runtime_zip(
                base / "empty.zip", members={"readme.txt": b"no binary"}
            )
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.download_runtime_candidate(
                    "llama",
                    "https://example.invalid/empty.zip",
                    base / "missing-binary",
                    runtime_identity.sha256_file(empty),
                    version="2.0",
                    platform=test_platform(),
                    downloader=self._downloader(empty),
                )
            self.assertEqual(caught.exception.code, "binary_missing")

    def test_download_refuses_non_http_url_and_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = make_runtime_zip(base / "runtime.zip")
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.download_runtime_candidate(
                    "llama",
                    "file:///tmp/runtime.zip",
                    base / "candidate",
                    runtime_identity.sha256_file(archive),
                    version="2.0",
                )
            self.assertEqual(caught.exception.code, "invalid_url")
            existing = base / "existing"
            existing.mkdir()
            (existing / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.download_runtime_candidate(
                    "llama",
                    "https://example.invalid/runtime.zip",
                    existing,
                    runtime_identity.sha256_file(archive),
                    version="2.0",
                    downloader=self._downloader(archive),
                )
            self.assertEqual(caught.exception.code, "candidate_exists")
            self.assertEqual(
                (existing / "keep.txt").read_text(encoding="utf-8"), "keep"
            )


class CombinedUpdateTests(unittest.TestCase):
    def _setup_app(self, base: Path):
        app = base / "app"
        source = make_app_bundle(base / "source-v1", marker="v1")
        report = install_transaction.install_directory(
            source, app, health_checker=lambda _root, _manifest: True
        )
        self.assertEqual(report.status, "committed")
        (app / "models").mkdir()
        (app / "models" / "model.gguf").write_bytes(b"precious model")
        state_dir = app / ".offgrid" / "command-center"
        state_dir.mkdir(parents=True)
        (state_dir / "state.json").write_text(
            '{"keep": true}\n', encoding="utf-8"
        )
        config = app / "config.json"
        config.write_bytes(b'{"offline": true, "custom": "keep-me"}\n')
        old_manifest = install_manifest.load_manifest(
            app / install_manifest.MANIFEST_NAME
        )
        return app, install_manifest.manifest_digest(old_manifest)

    def _setup_runtimes(self, app: Path, base: Path):
        llama_old = make_runtime(app / "runtime" / "llama", version="1.0")
        python_old = make_python_runtime(
            app / "runtime" / "python", version="3.9.0"
        )
        llama_new = make_runtime(base / "llama-v2", version="2.0")
        python_new = make_python_runtime(base / "python-v2", version="3.10.0")
        return {
            "llama_old": llama_old,
            "python_old": python_old,
            "llama_new": llama_new,
            "python_new": python_new,
            "llama_candidate": base / "llama-v2",
            "python_candidate": base / "python-v2",
        }

    def test_combined_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, old_digest = self._setup_app(base)
            runtimes = self._setup_runtimes(app, base)
            candidate = make_app_bundle(base / "source-v2", marker="v2")
            plan = runtime_update.plan_combined_update(
                app,
                candidate,
                runtimes={
                    "llama": runtimes["llama_candidate"],
                    "python": runtimes["python_candidate"],
                },
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
            )
            self.assertTrue(plan["allowed"], plan["blocked"])
            self.assertTrue(plan["dry_run"])
            self.assertEqual(plan["decision"], "allow")
            self.assertEqual(
                (app / "offgrid" / "cli.py").read_bytes(), b"# source v1\n"
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama"
                )["version"],
                "1.0",
            )
            self.assertFalse((app / "runtime" / "llama.previous").exists())
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(install_manifest.manifest_digest(manifest), old_digest)

    def test_combined_update_changes_app_and_runtimes_and_keeps_user_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, old_digest = self._setup_app(base)
            runtimes = self._setup_runtimes(app, base)
            candidate = make_app_bundle(
                base / "source-v2",
                marker="v2",
                config_json='{"offline": false}\n',
            )
            result = runtime_update.install_combined_update(
                app,
                candidate,
                runtimes={
                    "llama": runtimes["llama_candidate"],
                    "python": runtimes["python_candidate"],
                },
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
                health_checker=lambda _root: True,
                app_health_checker=lambda _root, _manifest: True,
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["changed"])
            self.assertIn("llama", result["runtimes"])
            self.assertIn("python", result["runtimes"])
            self.assertEqual(
                (app / "offgrid" / "cli.py").read_bytes(), b"# source v2\n"
            )
            self.assertEqual(
                (app / "models" / "model.gguf").read_bytes(), b"precious model"
            )
            self.assertEqual(
                (app / ".offgrid" / "command-center" / "state.json").read_text(
                    encoding="utf-8"
                ),
                '{"keep": true}\n',
            )
            self.assertEqual(
                (app / "config.json").read_bytes(),
                b'{"offline": true, "custom": "keep-me"}\n',
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama"
                )["runtime_id"],
                runtimes["llama_new"]["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama.previous"
                )["runtime_id"],
                runtimes["llama_old"]["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "python"
                )["runtime_id"],
                runtimes["python_new"]["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "python.previous"
                )["runtime_id"],
                runtimes["python_old"]["runtime_id"],
            )
            new_manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertNotEqual(
                install_manifest.manifest_digest(new_manifest), old_digest
            )

    def test_combined_failure_restores_app_and_every_changed_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, old_digest = self._setup_app(base)
            runtimes = self._setup_runtimes(app, base)
            candidate = make_app_bundle(base / "source-v2", marker="v2")
            calls = {"health": 0}

            def health(_root):
                calls["health"] += 1
                # python staged (1), python final (2), llama staged (3),
                # llama final (4) fails; rollback checks (5, 6) pass.
                return calls["health"] != 4

            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.install_combined_update(
                    app,
                    candidate,
                    runtimes={
                        "llama": runtimes["llama_candidate"],
                        "python": runtimes["python_candidate"],
                    },
                    platform=test_platform(),
                    active_server=False,
                    free_bytes=1024 ** 3,
                    health_checker=health,
                    app_health_checker=lambda _root, _manifest: True,
                )
            self.assertIn("previous app and runtime identity was restored", str(caught.exception))
            self.assertNotEqual(caught.exception.code, "app_install_failed")
            self.assertGreaterEqual(calls["health"], 6)
            self.assertTrue(caught.exception.report.get("rollback_complete"))
            self.assertEqual(caught.exception.report.get("rollback_errors"), [])
            self.assertEqual(
                (app / "offgrid" / "cli.py").read_bytes(), b"# source v1\n"
            )
            self.assertEqual(
                (app / "config.json").read_bytes(),
                b'{"offline": true, "custom": "keep-me"}\n',
            )
            self.assertEqual(
                (app / "models" / "model.gguf").read_bytes(), b"precious model"
            )
            self.assertEqual(
                (app / ".offgrid" / "command-center" / "state.json").read_text(
                    encoding="utf-8"
                ),
                '{"keep": true}\n',
            )
            restored_manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(
                install_manifest.manifest_digest(restored_manifest), old_digest
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama"
                )["runtime_id"],
                runtimes["llama_old"]["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "python"
                )["runtime_id"],
                runtimes["python_old"]["runtime_id"],
            )

    def test_combined_failure_undoes_a_fresh_runtime_without_partial_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, old_digest = self._setup_app(base)
            llama_old = make_runtime(app / "runtime" / "llama", version="1.0")
            make_python_runtime(base / "python-v2", version="3.10.0")
            self.assertFalse((app / "runtime" / "python").exists())
            candidate = make_app_bundle(base / "source-v2", marker="v2")
            calls = {"health": 0}

            def health(_root):
                calls["health"] += 1
                return calls["health"] != 4

            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.install_combined_update(
                    app,
                    candidate,
                    runtimes={
                        "llama": base / "llama-v2",
                        "python": base / "python-v2",
                    },
                    platform=test_platform(),
                    active_server=False,
                    free_bytes=1024 ** 3,
                    health_checker=health,
                    app_health_checker=lambda _root, _manifest: True,
                )
            self.assertTrue(caught.exception.report.get("rollback_complete"))
            self.assertFalse((app / "runtime" / "python").exists())
            self.assertTrue((app / "runtime" / "python.failed").is_dir())
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama"
                )["runtime_id"],
                llama_old["runtime_id"],
            )
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(install_manifest.manifest_digest(manifest), old_digest)

    def test_combined_app_install_failure_leaves_runtimes_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app, old_digest = self._setup_app(base)
            runtimes = self._setup_runtimes(app, base)
            candidate = make_app_bundle(base / "source-v2", marker="v2")
            with self.assertRaises(runtime_update.RuntimeUpdateError) as caught:
                runtime_update.install_combined_update(
                    app,
                    candidate,
                    runtimes={
                        "llama": runtimes["llama_candidate"],
                        "python": runtimes["python_candidate"],
                    },
                    platform=test_platform(),
                    active_server=False,
                    free_bytes=1024 ** 3,
                    health_checker=lambda _root: True,
                    app_health_checker=lambda _root, _manifest: False,
                )
            self.assertEqual(caught.exception.code, "app_install_failed")
            self.assertEqual(
                (app / "offgrid" / "cli.py").read_bytes(), b"# source v1\n"
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "llama"
                )["runtime_id"],
                runtimes["llama_old"]["runtime_id"],
            )
            self.assertEqual(
                runtime_identity.read_fingerprint(
                    app / "runtime" / "python"
                )["runtime_id"],
                runtimes["python_old"]["runtime_id"],
            )
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(install_manifest.manifest_digest(manifest), old_digest)

    def _installed_app_with_assets(self, base: Path) -> Path:
        source = make_app_bundle(
            base / "source-v1",
            marker="v1",
            models={"model.gguf": b"precious model"},
        )
        make_runtime(source / "runtime" / "llama", version="1.0")
        install_manifest.write_manifest(
            source,
            install_manifest.build_manifest(
                source,
                artifact_kind="full",
                platform="any",
                version="1.0.0",
            ),
        )
        app = base / "app"
        install_transaction.install_directory(
            source, app, health_checker=lambda _root, _manifest: True
        )
        return app

    def test_standalone_runtime_install_and_rollback_refresh_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = self._installed_app_with_assets(base)
            make_runtime(base / "llama-v2", version="2.0")
            installed = runtime_update.install_runtime_tree(
                app,
                "llama",
                base / "llama-v2",
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
                health_checker=lambda _root: True,
            )
            self.assertTrue(installed["changed"], installed)
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(manifest["runtimes"][0]["version"], "2.0")
            self.assertTrue(
                install_manifest.verify_manifest(
                    app, manifest, check_assets=True
                ).ok
            )

            rolled = runtime_update.rollback_runtime(
                app,
                "llama",
                platform=test_platform(),
                active_server=False,
                health_checker=lambda _root: True,
            )
            self.assertTrue(rolled["rolled_back"], rolled)
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(manifest["runtimes"][0]["version"], "1.0")
            self.assertTrue(
                install_manifest.verify_manifest(
                    app, manifest, check_assets=True
                ).ok
            )

    def test_combined_update_repairs_a_corrupt_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = self._installed_app_with_assets(base)
            (app / "runtime" / "llama" / "llama-server").write_bytes(
                b"broken llama binary"
            )
            make_runtime(base / "llama-v2", version="2.0")
            candidate = make_app_bundle(
                base / "source-v2",
                marker="v2",
                models={"model.gguf": b"precious model"},
            )
            plan = runtime_update.plan_combined_update(
                app,
                candidate,
                runtimes={"llama": base / "llama-v2"},
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
            )
            self.assertTrue(plan["allowed"], plan["blocked"])
            self.assertTrue((plan["runtimes"]["llama"].get("repair")))
            result = runtime_update.install_combined_update(
                app,
                candidate,
                runtimes={"llama": base / "llama-v2"},
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
                health_checker=lambda _root: True,
                app_health_checker=lambda _root, _manifest: True,
            )
            self.assertTrue(result["ok"], result)
            manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(manifest["runtimes"][0]["version"], "2.0")
            self.assertEqual(manifest["totals"]["models"], 1)
            self.assertTrue(
                install_manifest.verify_manifest(
                    app, manifest, check_assets=True
                ).ok
            )

    def test_combined_preserves_manifest_assets_and_blocks_model_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source_v1 = make_app_bundle(
                base / "source-v1",
                marker="v1",
                models={"model.gguf": b"precious model"},
            )
            app = base / "app"
            make_runtime(source_v1 / "runtime" / "llama", version="1.0")
            install_manifest.write_manifest(
                source_v1,
                install_manifest.build_manifest(
                    source_v1,
                    artifact_kind="full",
                    platform="any",
                    version="1.0.0",
                ),
            )
            install_transaction.install_directory(
                source_v1, app, health_checker=lambda _root, _manifest: True
            )
            old_manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(len(old_manifest["runtimes"]), 1)
            self.assertEqual(len(old_manifest["models"]), 1)

            removal_candidate = make_app_bundle(
                base / "source-remove", marker="remove"
            )
            blocked = runtime_update.plan_combined_update(
                app,
                removal_candidate,
                runtimes={},
                platform=test_platform(),
                active_server=False,
            )
            self.assertFalse(blocked["allowed"])
            self.assertIn("model_change_blocked", blocked["blocked_codes"])

            candidate_v2 = make_app_bundle(
                base / "source-v2",
                marker="v2",
                models={"model.gguf": b"precious model"},
            )
            make_runtime(base / "llama-v2", version="2.0")
            result = runtime_update.install_combined_update(
                app,
                candidate_v2,
                runtimes={"llama": base / "llama-v2"},
                platform=test_platform(),
                active_server=False,
                free_bytes=1024 ** 3,
                health_checker=lambda _root: True,
                app_health_checker=lambda _root, _manifest: True,
            )
            self.assertTrue(result["ok"], result)
            new_manifest = install_manifest.load_manifest(
                app / install_manifest.MANIFEST_NAME
            )
            self.assertEqual(
                [entry["path"] for entry in new_manifest["models"]],
                ["models/model.gguf"],
            )
            self.assertEqual(
                new_manifest["models"][0]["sha256"],
                old_manifest["models"][0]["sha256"],
            )
            self.assertEqual(
                [entry["path"] for entry in new_manifest["runtimes"]],
                ["runtime/llama"],
            )
            self.assertEqual(new_manifest["runtimes"][0]["version"], "2.0")
            self.assertNotEqual(
                new_manifest["runtimes"][0].get("fingerprint_sha256"),
                old_manifest["runtimes"][0].get("fingerprint_sha256"),
            )
            self.assertEqual(new_manifest["totals"]["models"], 1)
            self.assertEqual(new_manifest["totals"]["runtimes"], 1)
            checked = install_manifest.verify_manifest(
                app, new_manifest, check_assets=True
            )
            self.assertTrue(checked.ok, checked.errors)

    def test_combined_refuses_model_changes_and_unmanaged_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source_v1 = make_app_bundle(
                base / "source-v1", marker="v1", models={"model.gguf": b"old"}
            )
            app = base / "app"
            install_transaction.install_directory(
                source_v1, app, health_checker=lambda _root, _manifest: True
            )
            make_runtime(app / "runtime" / "llama", version="1.0")
            candidate_v2 = make_app_bundle(
                base / "source-v2", marker="v2", models={"model.gguf": b"new"}
            )
            plan = runtime_update.plan_combined_update(
                app,
                candidate_v2,
                runtimes={},
                platform=test_platform(),
                active_server=False,
            )
            self.assertFalse(plan["allowed"])
            self.assertIn("model_change_blocked", plan["blocked_codes"])
            unmanaged = base / "unmanaged"
            unmanaged.mkdir()
            plan = runtime_update.plan_combined_update(
                unmanaged,
                candidate_v2,
                runtimes={},
                platform=test_platform(),
                active_server=False,
            )
            self.assertFalse(plan["allowed"])
            self.assertIn("app_not_managed", plan["blocked_codes"])


if __name__ == "__main__":
    unittest.main()
