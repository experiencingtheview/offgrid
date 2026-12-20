"""Focused tests for runtime update planning, locking and recovery."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import cli, easy, runtime_identity, runtime_update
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


if __name__ == "__main__":
    unittest.main()
