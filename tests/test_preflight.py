"""Focused tests for the first-run setup preflight."""

import hashlib
import json
import multiprocessing
import os
import queue
import ssl
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from offgrid import preflight
from offgrid.config import Config
from offgrid.easy import (
    ENGINE_FREE_BYTES,
    INSTALL_LOCK_NAME,
    PINNED_LLAMA,
    PINNED_LLAMA_SHA256,
    RUNTIME_FINGERPRINT_NAME,
    EasyController,
    EasyError,
    InstallLock,
    _normalize_endpoint,
)


def _check(key="test", status=preflight.PASS, detail="ok", fix=""):
    return preflight.Check(key, key.title(), status, detail, fix)


def _report(*checks):
    return preflight.PreflightReport(tuple(checks), "2026-01-01T00:00:00Z", {})


def _try_install_lock_in_child(path, results):
    lock = InstallLock(Path(path))
    results.put(lock.acquire())
    lock.release()


class ArchitectureTests(unittest.TestCase):
    def test_supported_target_passes(self):
        check = preflight.check_architecture(
            system="Darwin", machine="arm64", pointer_bits=64
        )
        self.assertEqual(check.status, preflight.PASS)
        self.assertIn("macOS", check.detail)

    def test_unknown_cpu_is_refused(self):
        check = preflight.check_architecture(
            system="Linux", machine="armv7l", pointer_bits=64
        )
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("CPU architecture", check.detail)
        self.assertTrue(check.fix)

    def test_32_bit_python_is_refused(self):
        check = preflight.check_architecture(
            system="Windows", machine="AMD64", pointer_bits=32
        )
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("32-bit", check.detail)

    def test_unknown_os_is_refused(self):
        check = preflight.check_architecture(
            system="FreeBSD", machine="x86_64", pointer_bits=64
        )
        self.assertEqual(check.status, preflight.FAIL)

    def test_pinned_engine_targets_match_the_preflight(self):
        self.assertEqual(set(PINNED_LLAMA), set(preflight.SUPPORTED_TARGETS))

    def test_model_port_range_is_available_to_the_controller(self):
        self.assertEqual(preflight.MODEL_PORTS, (8089, 8090, 8091, 8092))


class DiskTests(unittest.TestCase):
    def test_short_disk_blocks_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(
                preflight.shutil,
                "disk_usage",
                return_value=SimpleNamespace(free=1024 ** 3),
            ):
                check = preflight.check_disk(Path(tmp), required_bytes=4 * 1024 ** 3)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("Only 1.0 GB", check.detail)
        self.assertIn("4.0 GB", check.detail)

    def test_enough_disk_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(
                preflight.shutil,
                "disk_usage",
                return_value=SimpleNamespace(free=10 * 1024 ** 3),
            ):
                check = preflight.check_disk(Path(tmp))
        self.assertEqual(check.status, preflight.PASS)
        self.assertIn("10.0 GB", check.detail)

    def test_unreadable_disk_is_a_warning_not_a_hard_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(
                preflight.shutil,
                "disk_usage",
                side_effect=OSError("network filesystem"),
            ):
                check = preflight.check_disk(Path(tmp))
        self.assertEqual(check.status, preflight.WARN)
        self.assertIn("could not be read", check.detail)


class WritableTests(unittest.TestCase):
    def test_actual_write_probe_leaves_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            work = Path(tmp) / "work"
            check = preflight.check_writable(root, work)
            self.assertEqual(check.status, preflight.PASS)
            self.assertEqual(list(root.glob(".offgrid-preflight-*")), [])
            self.assertEqual(list(work.glob(".offgrid-preflight-*")), [])

    def test_unwritable_folder_blocks_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            work = Path(tmp) / "work"

            def probe(path):
                if path.name == "models":
                    raise PermissionError("permission denied")
                path.mkdir(parents=True, exist_ok=True)

            check = preflight.check_writable(root, work, probe=probe)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("models", check.detail)
        self.assertIn("permission denied", check.detail)


class QuarantineTests(unittest.TestCase):
    def test_macos_quarantine_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launcher = root / "OffGrid.command"
            launcher.write_text("#!/bin/sh\n", encoding="utf-8")
            check = preflight.check_quarantine(
                root,
                system="Darwin",
                mac_has_quarantine=lambda path: path.name == "OffGrid.command",
            )
        self.assertEqual(check.status, preflight.WARN)
        self.assertIn("OffGrid.command", check.detail)
        self.assertIn("xattr -dr com.apple.quarantine", check.fix)

    def test_windows_mark_of_the_web_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "OffGrid.bat").write_text("@echo off\n", encoding="utf-8")
            check = preflight.check_quarantine(
                root,
                system="Windows",
                zone_text=lambda path: "ZoneId=3" if path.name == "OffGrid.bat" else "",
            )
        self.assertEqual(check.status, preflight.WARN)
        self.assertIn("OffGrid.bat", check.detail)
        self.assertIn("Unblock-File", check.fix)

    def test_other_systems_skip_the_marking_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            check = preflight.check_quarantine(Path(tmp), system="Linux")
        self.assertEqual(check.status, preflight.SKIP)


class ProxyTests(unittest.TestCase):
    def test_no_proxy_passes(self):
        check = preflight.check_proxy(settings={})
        self.assertEqual(check.status, preflight.PASS)

    def test_proxy_credentials_are_hidden(self):
        check = preflight.check_proxy(
            settings={"https": "http://user:super-secret@proxy.example:8080"}
        )
        self.assertEqual(check.status, preflight.PASS)
        self.assertIn("proxy.example:8080", check.detail)
        self.assertNotIn("super-secret", check.detail)
        self.assertNotIn("user", check.detail)

    def test_malformed_proxy_blocks_setup(self):
        check = preflight.check_proxy(settings={"https": "http://"})
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("malformed", check.detail)

    def test_socks_proxy_is_refused(self):
        check = preflight.check_proxy(settings={"https": "socks5://127.0.0.1:9050"})
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("unsupported scheme", check.detail)

    def test_http_only_proxy_warns_that_https_is_direct(self):
        check = preflight.check_proxy(settings={"http": "http://proxy.example:8080"})
        self.assertEqual(check.status, preflight.WARN)
        self.assertIn("HTTPS", check.detail)

    def test_proxy_environment_is_used_when_system_lookup_fails(self):
        with patch.object(preflight.urllib.request, "getproxies", side_effect=OSError("no")):
            with patch.dict(
                os.environ,
                {"HTTPS_PROXY": "http://proxy.example:8080", "HTTP_PROXY": ""},
                clear=False,
            ):
                settings = preflight._proxy_settings()
        self.assertEqual(settings["https"], "http://proxy.example:8080")


class TLSTests(unittest.TestCase):
    def test_https_probe_passes(self):
        check = preflight.check_tls(probe=lambda url, timeout: 200)
        self.assertEqual(check.status, preflight.PASS)
        self.assertIn("github.com", check.detail)

    def test_certificate_failure_is_explained(self):
        def probe(url, timeout):
            raise urllib.error.URLError(
                ssl.SSLCertVerificationError("certificate verify failed")
            )

        check = preflight.check_tls(probe=probe)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("certificate", check.detail.lower())
        self.assertIn("root certificate", check.fix)

    def test_proxy_authentication_failure_is_not_hidden(self):
        def probe(url, timeout):
            raise urllib.error.HTTPError(url, 407, "proxy auth required", {}, None)

        check = preflight.check_tls(probe=probe)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("407", check.detail)
        self.assertIn("HTTPS_PROXY", check.fix)

    def test_probe_returning_407_is_a_failure(self):
        check = preflight.check_tls(probe=lambda url, timeout: 407)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("proxy requires authentication", check.detail)

    def test_generic_connection_failure_is_not_hidden(self):
        def probe(url, timeout):
            raise urllib.error.URLError("connection refused")

        check = preflight.check_tls(probe=probe)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("could not reach", check.detail)
        self.assertIn("proxy", check.fix)


class PortTests(unittest.TestCase):
    def test_free_ports_pass(self):
        check = preflight.check_ports(available=lambda port: True)
        self.assertEqual(check.status, preflight.PASS)

    def test_busy_preferred_port_is_a_warning(self):
        check = preflight.check_ports(available=lambda port: port != 8089)
        self.assertEqual(check.status, preflight.WARN)
        self.assertIn("8089", check.detail)

    def test_every_model_port_busy_blocks_setup(self):
        check = preflight.check_ports(available=lambda port: port not in preflight.MODEL_PORTS)
        self.assertEqual(check.status, preflight.FAIL)
        self.assertIn("No local AI port", check.detail)


class ReportTests(unittest.TestCase):
    def test_report_text_includes_fixes_and_hides_credentials(self):
        report = _report(
            _check("disk", preflight.PASS, "3.0 GB free"),
            _check("proxy", preflight.FAIL, "proxy.example could not connect", "fix it"),
        )
        text = report.as_text()
        self.assertIn("OffGrid first-run diagnostics", text)
        self.assertIn("[FAIL] Proxy: proxy.example", text)
        self.assertIn("fix: fix it", text)
        self.assertIn("BLOCKED", text)
        self.assertNotIn("super-secret", text)

    def test_report_is_serialisable_for_the_setup_api(self):
        report = _report(_check())
        payload = report.as_dict()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["blocked"])
        self.assertEqual(payload["checks"][0]["key"], "test")
        self.assertIn("OffGrid first-run diagnostics", payload["report"])

    def test_run_collects_all_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            work = Path(tmp) / "work"
            with patch.object(
                preflight, "check_architecture", return_value=_check("architecture")
            ), patch.object(preflight, "check_quarantine", return_value=_check("quarantine")), patch.object(
                preflight, "check_proxy", return_value=_check("proxy")
            ), patch.object(preflight, "check_tls", return_value=_check("tls")), patch.object(
                preflight, "check_ports", return_value=_check("ports")
            ):
                report = preflight.run(root, work)
        self.assertTrue(report.ok)
        self.assertEqual(
            [check.key for check in report.checks],
            ["architecture", "disk", "folders", "quarantine", "proxy", "tls", "ports"],
        )
        self.assertIn("All checks passed.", report.summary)
        self.assertIn("App folder:", report.as_text())

    def test_offline_mode_skips_network_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            work = Path(tmp) / "work"
            with patch.object(
                preflight, "check_architecture", return_value=_check("architecture")
            ), patch.object(preflight, "check_quarantine", return_value=_check("quarantine")), patch.object(
                preflight, "check_proxy", return_value=_check("proxy")
            ), patch.object(preflight, "check_ports", return_value=_check("ports")), patch.object(
                preflight, "check_tls"
            ) as tls:
                report = preflight.run(root, work, network=False)
        tls.assert_not_called()
        self.assertEqual(report.checks[-2].key, "tls")
        self.assertEqual(report.checks[-2].status, preflight.SKIP)


class ControllerTests(unittest.TestCase):
    def _controller(self, root):
        controller = EasyController(Config(endpoint="http://127.0.0.1:1/v1"), root / "work")
        controller.app_root = root / "app"
        return controller

    def test_status_exposes_the_preflight_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            controller._preflight = _report(_check("disk"))
            status = controller.status()
        self.assertEqual(status["preflight"]["checks"][0]["key"], "disk")
        self.assertTrue(status["preflight"]["ok"])

    def test_check_stops_at_a_blocked_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            failed = _report(_check("disk", preflight.FAIL, "not enough space", "free space"))
            def refresh():
                controller._preflight = failed
                return failed

            with patch("offgrid.easy._probe", return_value=(False, "")), patch(
                "offgrid.easy.discover", return_value=[]
            ), patch.object(controller, "_model_path", return_value=None), patch.object(
                controller, "_llama_binary", return_value=None
            ), patch.object(controller, "_refresh_preflight", side_effect=refresh):
                status = controller.check()
        self.assertEqual(status["stage"], "preflight")
        self.assertIn("before setup downloads", status["message"])
        self.assertFalse(status["preflight"]["ok"])
        self.assertFalse(controller._install_lock.locked())

    def test_install_does_not_start_when_the_stored_report_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            controller._preflight = _report(
                _check("disk", preflight.FAIL, "not enough space", "free space")
            )
            with patch.object(controller, "_install_locked") as install:
                status = controller.start_install()
        self.assertEqual(status["stage"], "preflight")
        install.assert_not_called()
        self.assertFalse(controller._install_lock.locked())

    def test_install_lock_is_shared_with_another_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / INSTALL_LOCK_NAME
            parent = InstallLock(path)
            self.assertTrue(parent.acquire())
            context = multiprocessing.get_context("spawn")
            results = context.Queue()
            child = context.Process(
                target=_try_install_lock_in_child,
                args=(str(path), results),
            )
            try:
                child.start()
                acquired = None
                deadline = time.monotonic() + 60.0
                while time.monotonic() < deadline:
                    try:
                        acquired = results.get(timeout=0.5)
                        break
                    except queue.Empty:
                        if not child.is_alive():
                            try:
                                acquired = results.get(timeout=1.0)
                            except queue.Empty:
                                acquired = None
                            break
                self.assertIsNotNone(
                    acquired, "the install lock child did not report a result"
                )
                self.assertFalse(acquired)
            finally:
                child.join(timeout=15)
                if child.is_alive():
                    child.terminate()
                    child.join(timeout=5)
                parent.release()
                results.close()
                results.join_thread()
            self.assertEqual(child.exitcode, 0)
            self.assertTrue(parent.acquire())
            parent.release()


    def test_start_install_reports_the_cross_process_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            controller._install_lock_guard = SimpleNamespace(
                acquire=lambda: False, release=lambda: None
            )
            with patch.object(controller, "_install_locked") as install:
                status = controller.start_install()
        self.assertEqual(status["stage"], "error")
        self.assertIn("another OffGrid window", status["message"])
        install.assert_not_called()
        self.assertFalse(controller._install_lock.locked())

    def test_runtime_fingerprint_rejects_unmarked_or_modified_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            binary = controller.runtime_dir / "llama-server"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"runtime binary")
            with patch("offgrid.easy.platform_key", return_value=("linux", "x64")):
                # A binary with no marker is an incomplete install.
                self.assertIsNone(controller._llama_binary())
                controller._write_runtime_fingerprint(binary)
                self.assertEqual(controller._llama_binary(), binary)
                marker = controller.runtime_dir / RUNTIME_FINGERPRINT_NAME
                payload = json.loads(marker.read_text(encoding="utf-8"))
                self.assertEqual(
                    payload["archive_sha256"],
                    PINNED_LLAMA_SHA256[("linux", "x64")],
                )
                # A marker for another build of the same name is not trusted.
                payload["binary_sha256"] = hashlib.sha256(b"other").hexdigest()
                marker.write_text(json.dumps(payload), encoding="utf-8")
                self.assertIsNone(controller._llama_binary())
                # A full bundle may install a different release, but its own
                # marker (with no pinned archive digest) is still valid.
                payload["binary_sha256"] = hashlib.sha256(b"runtime binary").hexdigest()
                payload["version"] = "bundle-release"
                payload["archive_sha256"] = ""
                marker.write_text(json.dumps(payload), encoding="utf-8")
                self.assertEqual(controller._llama_binary(), binary)

    def test_install_rechecks_immediately_before_downloading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            failed = _report(_check("tls", preflight.FAIL, "certificate failed", "fix it"))
            with patch("offgrid.easy._probe", return_value=(False, "")), patch(
                "offgrid.easy.discover", return_value=[]
            ), patch.object(controller, "_model_path", return_value=None), patch.object(
                controller, "_llama_binary", return_value=None
            ), patch.object(controller, "_refresh_preflight", return_value=failed), patch.object(
                controller, "_ensure_runtime"
            ) as ensure_runtime:
                controller._install_locked()
        self.assertEqual(controller.status()["stage"], "preflight")
        ensure_runtime.assert_not_called()

    def test_status_offers_a_tiny_starter_the_phone_2b_and_the_3b_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            status = controller.status()
        self.assertEqual(status["model_key"], "0.5b")
        self.assertIn("0.4 GB", status["model_size"])
        self.assertEqual([item["key"] for item in status["models"]], ["0.5b", "2b", "3b"])
        self.assertFalse(status["deferred"])

    def test_choose_model_rejects_unknown_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            with self.assertRaises(EasyError):
                controller.choose_model("70b")
            status = controller.choose_model("3b")
        self.assertEqual(status["model_key"], "3b")

    def test_endpoint_addresses_stay_on_this_computer(self):
        self.assertEqual(
            _normalize_endpoint("127.0.0.1:11434"),
            "http://127.0.0.1:11434/v1",
        )
        self.assertEqual(
            _normalize_endpoint("http://localhost:1234/v1/"),
            "http://localhost:1234/v1",
        )
        with self.assertRaises(EasyError):
            _normalize_endpoint("https://example.com/v1")
        with self.assertRaises(EasyError):
            _normalize_endpoint("")

    def test_preflight_uses_the_selected_models_disk_requirement(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            with patch("offgrid.easy.preflight.run", return_value=_report(_check("disk"))) as run:
                controller._refresh_preflight()
                self.assertEqual(
                    run.call_args.kwargs["required_bytes"],
                    ENGINE_FREE_BYTES + 1024 ** 3,
                )
                self.assertIn("0.5B", run.call_args.kwargs["model_label"])
                controller.choose_model("3b")
                controller._refresh_preflight()
                self.assertEqual(
                    run.call_args.kwargs["required_bytes"],
                    ENGINE_FREE_BYTES + 3 * 1024 ** 3,
                )
                self.assertIn("3B", run.call_args.kwargs["model_label"])

    def test_connect_endpoint_probes_and_marks_the_setup_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            with patch("offgrid.easy._probe", return_value=(True, "qwen2.5-coder")) as probe, patch.object(
                controller, "_start_studio", return_value="http://127.0.0.1:8099/"
            ):
                status = controller.connect_endpoint("127.0.0.1:11434/v1")
        probe.assert_called_once_with("http://127.0.0.1:11434/v1")
        self.assertTrue(status["ready"])
        self.assertEqual(status["source"], "existing")
        self.assertEqual(controller.config.model, "qwen2.5-coder")

    def test_install_downloads_the_selected_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            controller.choose_model("3b")
            model = controller.models_dir / "Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf"
            with patch("offgrid.easy._probe", return_value=(False, "")), patch(
                "offgrid.easy.discover", return_value=[]
            ), patch.object(controller, "_model_path", return_value=None), patch.object(
                controller, "_llama_binary", return_value=Path("/bin/true")
            ), patch.object(
                controller, "_refresh_preflight", return_value=_report(_check("disk"))
            ), patch.object(controller, "_require_free_space") as free_space, patch.object(
                controller, "_download_model", return_value=model
            ) as download, patch.object(
                controller, "_start_model_server", return_value="http://127.0.0.1:8089/v1"
            ), patch.object(controller, "_mark_ready"):
                controller._install_locked()
        download.assert_called_once_with("3b")
        self.assertIn(3 * 1024 ** 3, [call.args[0] for call in free_space.call_args_list])

    def test_defer_opens_studio_without_a_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(root)
            with patch.object(
                controller, "_start_studio", return_value="http://127.0.0.1:8099/"
            ) as studio, patch("offgrid.easy._probe") as probe:
                status = controller.defer_model()
        probe.assert_not_called()
        studio.assert_called_once_with()
        self.assertFalse(status["ready"])
        self.assertEqual(status["stage"], "deferred")
        self.assertEqual(status["studio_url"], "http://127.0.0.1:8099/")
        self.assertTrue(status["deferred"])
        self.assertEqual(status["source"], "deferred")
        self.assertTrue(controller.config.model_deferred)
        self.assertEqual(controller.open_studio(), "http://127.0.0.1:8099/")


if __name__ == "__main__":
    unittest.main()
