"""Tests for the read-only phone hub self-test and shared defaults."""

from __future__ import annotations

import json
import os
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from scripts import termux_selftest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "termux_selftest.py"
CHECK_IDS = [
    "studio_key",
    "port",
    "health",
    "battery_source",
    "wake_lock",
    "notifications",
    "boot_hook",
    "watchpet",
    "model_load",
    "peer",
    "voice_helper",
]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        route = self.server.routes.get(path)
        if route is None:
            self.send_response(404)
            self.end_headers()
            return
        if callable(route):
            code, payload = route(self.headers)
        else:
            code, payload = route
        if isinstance(payload, dict):
            body = json.dumps(payload).encode("utf-8")
            content_type = "application/json"
        elif isinstance(payload, str):
            body = payload.encode("utf-8")
            content_type = "text/plain"
        else:
            body = bytes(payload)
            content_type = "application/octet-stream"
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


@contextmanager
def local_http(routes):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.routes = dict(routes)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def closed_port():
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class SelfTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "offgrid"
        self.root.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        self.supply = base / "power_supply"
        self.state = self.home / ".offgrid" / "termux-hub"
        self.state.mkdir(parents=True)
        if os.name == "posix":
            self.state.chmod(0o700)
        self.make_battery()
        self.make_key()

    def make_battery(self, capacity="50", status="Discharging", temp="320"):
        battery = self.supply / "battery"
        battery.mkdir(parents=True, exist_ok=True)
        (battery / "type").write_text("Battery\n", encoding="utf-8")
        (battery / "present").write_text("1\n", encoding="utf-8")
        (battery / "capacity").write_text(capacity + "\n", encoding="utf-8")
        (battery / "status").write_text(status + "\n", encoding="utf-8")
        (battery / "health").write_text("Good\n", encoding="utf-8")
        (battery / "temp").write_text(temp + "\n", encoding="utf-8")
        return battery

    def make_key(self, secret="FAKE_STUDIO_KEY_123456", mode=0o600):
        key = self.state / "studio-key"
        key.write_text(secret + "\n", encoding="utf-8")
        key.chmod(mode)
        return key

    def make_env(self, **extra):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("OFFGRID_")
        }
        env.update(
            {
                "HOME": str(self.home),
                "PATH": "",
                "OFFGRID_POWER_SUPPLY_PATH": str(self.supply),
                "OFFGRID_HUB_STATE_DIR": str(self.state),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        env.update(extra)
        return env

    def run_selftest(self, env=None, *, root=None, home=None, **kwargs):
        env = self.make_env() if env is None else env
        root = self.root if root is None else root
        home = self.home if home is None else home
        options = {
            "port": closed_port(),
            "voice_port": closed_port(),
            "model_port": closed_port(),
            "timeout": 0.2,
        }
        options.update(kwargs)
        with patch.dict(os.environ, env, clear=True):
            check = termux_selftest.SelfTest(
                root, home=home, environ=env, **options
            )
            return check.run()

    @staticmethod
    def checks(report):
        return {item["id"]: item for item in report["checks"]}


class ReportShapeTests(SelfTestBase):
    def test_report_has_every_check_and_read_only_contract(self):
        before = sorted(
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
        )
        report = self.run_selftest()
        self.assertEqual(report["schema"], termux_selftest.REPORT_SCHEMA)
        self.assertTrue(report["read_only"])
        self.assertTrue(report["generated_at"].endswith("Z"))
        self.assertEqual([item["id"] for item in report["checks"]], CHECK_IDS)
        self.assertTrue(all(item["title"] for item in report["checks"]))
        valid_statuses = {"pass", "warn", "fail", "skip"}
        self.assertTrue(
            all(item["status"] in valid_statuses for item in report["checks"])
        )
        counts = report["counts"]
        self.assertEqual(sum(counts.values()), len(CHECK_IDS))
        expected = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
        for item in report["checks"]:
            expected[item["status"]] += 1
        self.assertEqual(counts, expected)
        if counts["fail"]:
            self.assertEqual(report["overall"], "fail")
        elif counts["warn"]:
            self.assertEqual(report["overall"], "warn")
        else:
            self.assertEqual(report["overall"], "ok")
        after = sorted(
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
        )
        self.assertEqual(before, after)

    def test_human_report_is_shareable_and_marked_read_only(self):
        env = self.make_env()
        with patch.dict(os.environ, env, clear=True):
            check = termux_selftest.SelfTest(
                self.root,
                home=self.home,
                environ=env,
                port=closed_port(),
                voice_port=closed_port(),
                model_port=closed_port(),
                timeout=0.2,
            )
            report = check.run()
        text = check.render_human(report)
        self.assertIn("OffGrid phone self-test (read-only)", text)
        for ident in CHECK_IDS:
            self.assertIn(ident, text)
        self.assertIn("Summary:", text)
        self.assertIn("Overall:", text)
        self.assertIn("No files were changed by this check.", text)
        self.assertIn("no keys, tokens, cookies or chat text", text)
        self.assertIn("PASS", text)
        self.assertIn("WARN", text)

    def test_corrupt_fleet_registry_and_broken_battery_do_not_raise(self):
        registry = self.root / ".offgrid" / "fleet.json"
        registry.parent.mkdir(parents=True)
        registry.write_text("{not json", encoding="utf-8")

        class BrokenBattery:
            def policy_from_env(self, environ):
                raise ValueError("boom from battery")

        report = self.run_selftest(battery=BrokenBattery())
        checks = self.checks(report)
        self.assertEqual(checks["peer"]["status"], "fail")
        self.assertIn("not valid JSON", checks["peer"]["detail"])
        self.assertEqual(checks["battery_source"]["status"], "fail")
        self.assertIn("boom from battery", checks["battery_source"]["detail"])
        self.assertEqual(len(report["checks"]), len(CHECK_IDS))

    def test_check_exceptions_become_failed_checks(self):
        class Exploding(termux_selftest.SelfTest):
            def _check_health(self):
                raise RuntimeError("secret failure")

        env = self.make_env(OFFGRID_STUDIO_KEY="FAKE_ENV_SECRET_ABC123")
        with patch.dict(os.environ, env, clear=True):
            check = Exploding(
                self.root,
                home=self.home,
                environ=env,
                port=closed_port(),
                voice_port=closed_port(),
                model_port=closed_port(),
                timeout=0.2,
            )
            report = check.run()
        item = self.checks(report)["health"]
        self.assertEqual(item["status"], "fail")
        self.assertIn("RuntimeError", item["detail"])
        self.assertNotIn("FAKE_ENV_SECRET_ABC123", json.dumps(report))


class HubCheckTests(SelfTestBase):
    def test_port_and_health_pass_with_a_working_hub_and_fail_when_closed(self):
        env = self.make_env()
        with local_http(
            {"/health": (200, {"status": "ok", "app": "OffGrid Studio"})}
        ) as port:
            report = self.run_selftest(env, port=port)
            checks = self.checks(report)
            self.assertEqual(checks["port"]["status"], "pass")
            self.assertIn(f"127.0.0.1:{port}", checks["port"]["detail"])
            self.assertEqual(checks["health"]["status"], "pass")
            self.assertIn("OffGrid Studio", checks["health"]["detail"])
        report = self.run_selftest(env, port=port)
        checks = self.checks(report)
        self.assertEqual(checks["port"]["status"], "fail")
        self.assertTrue(
            "not listening" in checks["port"]["detail"]
            or "timed out" in checks["port"]["detail"],
            checks["port"]["detail"],
        )
        self.assertEqual(checks["health"]["status"], "fail")

    def test_health_rejects_bad_json_bad_status_and_http_error(self):
        env = self.make_env()
        with local_http({"/health": (503, "down")}) as port:
            report = self.run_selftest(env, port=port)
            self.assertEqual(self.checks(report)["health"]["status"], "fail")
            self.assertIn("HTTP 503", self.checks(report)["health"]["detail"])
        with local_http({"/health": (200, "{bad json")}) as port:
            report = self.run_selftest(env, port=port)
            self.assertEqual(self.checks(report)["health"]["status"], "fail")
            self.assertIn("not JSON", self.checks(report)["health"]["detail"])
        with local_http(
            {"/health": (200, {"status": "starting", "app": "OffGrid Studio"})}
        ) as port:
            report = self.run_selftest(env, port=port)
            self.assertEqual(self.checks(report)["health"]["status"], "fail")
            self.assertIn("did not report status ok", self.checks(report)["health"]["detail"])

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_state_and_key_permissions(self):
        report = self.run_selftest()
        self.assertEqual(self.checks(report)["studio_key"]["status"], "pass")
        self.assertIn("mode 600", self.checks(report)["studio_key"]["detail"])
        self.assertNotIn("FAKE_STUDIO_KEY_123456", json.dumps(report))

        self.make_key(mode=0o644)
        report = self.run_selftest()
        self.assertEqual(self.checks(report)["studio_key"]["status"], "fail")
        self.assertIn("expected 600", self.checks(report)["studio_key"]["detail"])

        self.make_key(mode=0o600)
        self.state.chmod(0o755)
        report = self.run_selftest()
        self.assertEqual(self.checks(report)["studio_key"]["status"], "fail")
        self.assertIn("state directory mode", self.checks(report)["studio_key"]["detail"])
        self.assertIn("expected 700", self.checks(report)["studio_key"]["detail"])

    @unittest.skipUnless(os.name == "posix", "symlink behavior differs on Windows")
    def test_symlink_key_is_rejected(self):
        target = self.home / "somewhere-else"
        target.write_text("FAKE_KEY_SHOULD_NOT_LEAK\n", encoding="utf-8")
        key = self.state / "studio-key"
        key.unlink()
        key.symlink_to(target)
        report = self.run_selftest()
        item = self.checks(report)["studio_key"]
        self.assertEqual(item["status"], "fail")
        self.assertIn("symlink", item["detail"])
        self.assertNotIn("FAKE_KEY_SHOULD_NOT_LEAK", json.dumps(report))

    def test_missing_state_and_key_warn_without_creating_them(self):
        for path in sorted(self.state.rglob("*"), reverse=True):
            path.unlink()
        self.state.rmdir()
        self.home.joinpath(".offgrid").rmdir()
        report = self.run_selftest()
        item = self.checks(report)["studio_key"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("state directory does not exist yet", item["detail"])
        self.assertIn("Studio key file does not exist yet", item["detail"])
        self.assertFalse(self.state.exists())


class HttpsSchemeTests(SelfTestBase):
    def capture_health(self, env=None, **kwargs):
        urls = []

        def fake_open(url, timeout, headers):
            urls.append(url)
            return 200, b'{"status": "ok", "app": "OffGrid Studio"}'

        report = self.run_selftest(env, open_url=fake_open, **kwargs)
        suffix = ":%d/health" % report["hub_port"]
        hub_health = [url for url in urls if url.endswith(suffix)]
        return report, hub_health, self.checks(report)

    def test_explicit_scheme_and_auto_env_marker_precedence(self):
        marker = self.state / "hub-https"
        report, urls, checks = self.capture_health(scheme="https")
        self.assertEqual(report["hub_scheme"], "https")
        self.assertEqual(urls, ["https://127.0.0.1:%d/health" % report["hub_port"]])
        self.assertEqual(checks["health"]["status"], "pass")
        self.assertIn("over https", checks["health"]["detail"])
        self.assertIn("self-signed", checks["health"]["detail"])

        env = self.make_env()
        marker.write_text("1\n", encoding="utf-8")
        report, urls, _ = self.capture_health(env)
        self.assertEqual(report["hub_scheme"], "https")
        self.assertTrue(urls[0].startswith("https://"))

        # A set environment variable overrides the saved marker, even when 0.
        env_off = self.make_env(OFFGRID_HUB_HTTPS="0")
        report, urls, _ = self.capture_health(env_off)
        self.assertEqual(report["hub_scheme"], "http")
        self.assertTrue(urls[0].startswith("http://"))

        marker.write_text("0\n", encoding="utf-8")
        env_on = self.make_env(OFFGRID_HUB_HTTPS="yes")
        report, urls, _ = self.capture_health(env_on)
        self.assertEqual(report["hub_scheme"], "https")
        self.assertTrue(urls[0].startswith("https://"))

        # Explicit --scheme wins over both the environment and saved state.
        report, urls, _ = self.capture_health(env_on, scheme="http")
        self.assertEqual(report["hub_scheme"], "http")
        self.assertTrue(urls[0].startswith("http://"))
        report, urls, _ = self.capture_health(env_off, scheme="https")
        self.assertEqual(report["hub_scheme"], "https")
        self.assertTrue(urls[0].startswith("https://"))

        marker.write_text("0\n", encoding="utf-8")
        report, urls, _ = self.capture_health(self.make_env())
        self.assertEqual(report["hub_scheme"], "http")
        marker.write_text("not-a-mode\n", encoding="utf-8")
        report, urls, _ = self.capture_health(self.make_env())
        self.assertEqual(report["hub_scheme"], "http")

    def test_human_report_shows_https_scheme(self):
        env = self.make_env()
        with patch.dict(os.environ, env, clear=True):
            check = termux_selftest.SelfTest(
                self.root,
                home=self.home,
                environ=env,
                port=closed_port(),
                voice_port=closed_port(),
                model_port=closed_port(),
                timeout=0.2,
                scheme="https",
            )
            report = check.run()
        self.assertIn("Hub: https://127.0.0.1:%d/" % report["hub_port"], check.render_human(report))
        self.assertEqual(report["hub_scheme"], "https")
        health = self.checks(report)["health"]
        self.assertEqual(health["status"], "fail")
        self.assertIn("over https", health["detail"])

    @unittest.skipUnless(os.name == "posix", "symbolic links need POSIX")
    def test_saved_https_marker_symlink_is_ignored(self):
        target = self.state / "marker-target"
        target.write_text("1\n", encoding="utf-8")
        marker = self.state / "hub-https"
        try:
            os.symlink(target, marker)
        except OSError as exc:
            self.skipTest(f"cannot create symlink: {exc}")
        report, urls, _ = self.capture_health(self.make_env())
        self.assertEqual(report["hub_scheme"], "http")
        self.assertTrue(urls[0].startswith("http://"))

    def test_https_health_accepts_local_self_signed_certificate(self):
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("openssl is needed to create a temporary certificate")
        cert_dir = tempfile.TemporaryDirectory(prefix="selftest-tls-")
        self.addCleanup(cert_dir.cleanup)
        base = Path(cert_dir.name)
        cert = base / "cert.pem"
        key = base / "key.pem"
        created = subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-sha256",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if created.returncode != 0:
            self.skipTest("openssl could not create a temporary certificate")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        server.daemon_threads = True
        server.routes = {"/health": (200, {"status": "ok", "app": "OffGrid Studio"})}
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            env = self.make_env()
            report = self.run_selftest(env, port=port, scheme="https")
            checks = self.checks(report)
            self.assertEqual(checks["health"]["status"], "pass", checks["health"])
            self.assertIn("over https", checks["health"]["detail"])
            self.assertIn("self-signed", checks["health"]["detail"])
            status, body = termux_selftest._http_get(
                "https://127.0.0.1:%d/health" % port, 5.0, {}
            )
            self.assertEqual(status, 200)
            self.assertIn(b"OffGrid Studio", body)

            server.routes["/health"] = (503, "down")
            report = self.run_selftest(env, port=port, scheme="https")
            health = self.checks(report)["health"]
            self.assertEqual(health["status"], "fail")
            self.assertIn("HTTP 503 over https", health["detail"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_https_scheme_against_plain_http_server_fails(self):
        env = self.make_env()
        with local_http(
            {"/health": (200, {"status": "ok", "app": "OffGrid Studio"})}
        ) as port:
            report = self.run_selftest(env, port=port, scheme="https")
            health = self.checks(report)["health"]
            self.assertEqual(health["status"], "fail")
            self.assertIn("https", health["detail"])

    def test_cli_scheme_flag_is_validated_and_used(self):
        env = self.make_env()
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.root),
                "--home",
                str(self.home),
                "--port",
                str(closed_port()),
                "--voice-port",
                str(closed_port()),
                "--model-port",
                str(closed_port()),
                "--timeout",
                "0.2",
                "--scheme",
                "https",
                "--json",
            ],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["hub_scheme"], "https")
        health = {item["id"]: item for item in report["checks"]}["health"]
        self.assertEqual(health["status"], "fail")
        self.assertIn("https", health["detail"])
        bad = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), "--scheme", "ftp"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn("Traceback", bad.stderr)

    def test_invalid_direct_scheme_raises(self):
        with self.assertRaises(ValueError):
            termux_selftest._resolve_scheme("ftp", {}, self.state)


class BatteryAndTermuxCheckTests(SelfTestBase):
    def test_battery_sysfs_fallback_and_guard_decision_are_visible(self):
        self.make_battery(capacity="15")
        report = self.run_selftest()
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "warn")
        self.assertIn(str(self.supply / "battery"), item["detail"])
        self.assertIn("termux-api fallback: termux-battery-status is not installed", item["detail"])
        self.assertIn("WOULD PAUSE", item["detail"])
        self.assertIn("15%", item["detail"])

        self.make_battery(capacity="50")
        report = self.run_selftest()
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "pass")
        self.assertIn("ALLOW", item["detail"])
        self.assertIn("termux-api fallback:", item["detail"])

    def test_battery_guard_disabled_bad_policy_missing_and_non_termux(self):
        env = self.make_env(OFFGRID_HUB_BATTERY_GUARD="0")
        report = self.run_selftest(env)
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "pass")
        self.assertIn("guard disabled", item["detail"])

        env = self.make_env(OFFGRID_HUB_MAX_TEMP_C="45C")
        report = self.run_selftest(env)
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "fail")
        self.assertIn("battery policy is invalid", item["detail"])
        self.assertIn("OFFGRID_HUB_MAX_TEMP_C", item["detail"])

        env = self.make_env(
            OFFGRID_POWER_SUPPLY_PATH=str(self.supply / "missing")
        )
        report = self.run_selftest(env)
        self.assertEqual(self.checks(report)["battery_source"]["status"], "skip")
        self.assertIn("not running in Termux", self.checks(report)["battery_source"]["detail"])

        report = self.run_selftest(env, termux=True)
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "fail")
        self.assertIn("no readable battery", item["detail"])

    def test_battery_pause_marker_is_reported_without_changes(self):
        self.make_battery(capacity="25")
        marker = self.state / "battery-pause"
        marker.write_text("waiting for temperature\n", encoding="utf-8")
        report = self.run_selftest()
        item = self.checks(report)["battery_source"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("pause marker active", item["detail"])
        self.assertIn("WOULD PAUSE", item["detail"])
        self.assertEqual(marker.read_text(encoding="utf-8"), "waiting for temperature\n")

    def test_wake_lock_notifications_and_boot_hook_statuses(self):
        report = self.run_selftest()
        checks = self.checks(report)
        self.assertEqual(checks["wake_lock"]["status"], "skip")
        self.assertEqual(checks["notifications"]["status"], "skip")

        report = self.run_selftest(termux=True, which=lambda name: None)
        checks = self.checks(report)
        self.assertEqual(checks["wake_lock"]["status"], "fail")
        self.assertIn("termux-wake-lock is missing", checks["wake_lock"]["detail"])
        self.assertEqual(checks["notifications"]["status"], "warn")
        self.assertIn("termux-notification is missing", checks["notifications"]["detail"])
        self.assertEqual(checks["boot_hook"]["status"], "warn")
        self.assertIn("not installed", checks["boot_hook"]["detail"])

        binary_lookup = lambda name: "/fake/" + name
        marker = self.state / "wakelock"
        marker.write_text("", encoding="utf-8")
        boot = self.home / ".termux" / "boot" / "offgrid-hub"
        boot.parent.mkdir(parents=True)
        boot.write_text("#!/bin/sh\n", encoding="utf-8")
        if os.name == "posix":
            boot.chmod(0o700)
        report = self.run_selftest(termux=True, which=binary_lookup)
        checks = self.checks(report)
        self.assertEqual(checks["wake_lock"]["status"], "pass")
        self.assertEqual(checks["notifications"]["status"], "pass")
        self.assertEqual(checks["boot_hook"]["status"], "pass")
        self.assertIn(str(boot), checks["boot_hook"]["detail"])

        marker.unlink()
        report = self.run_selftest(termux=True, which=binary_lookup)
        self.assertEqual(self.checks(report)["wake_lock"]["status"], "warn")
        self.assertIn("no recorded wake lock", self.checks(report)["wake_lock"]["detail"])

    @unittest.skipUnless(os.name == "posix", "POSIX executable bit")
    def test_boot_hook_without_execute_bit_warns(self):
        boot = self.home / ".termux" / "boot" / "offgrid-hub"
        boot.parent.mkdir(parents=True)
        boot.write_text("#!/bin/sh\n", encoding="utf-8")
        boot.chmod(0o600)
        report = self.run_selftest()
        item = self.checks(report)["boot_hook"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("not executable", item["detail"])

    def test_watchpet_job_missing_partial_and_installed(self):
        report = self.run_selftest()
        item = self.checks(report)["watchpet"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("not installed", item["detail"])

        job = self.state / "watchpet-job"
        job.write_text("job=8099\nperiod_ms=900000\n", encoding="utf-8")
        report = self.run_selftest()
        item = self.checks(report)["watchpet"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("partly installed", item["detail"])

        wrapper = self.state / "watchpet-job.sh"
        wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
        if os.name == "posix":
            wrapper.chmod(0o700)
        last = self.state / "watchpet-last"
        last.write_text(
            "status=up\nchecked=1700000000\nport=8099\nignored=DO_NOT_SHOW\n",
            encoding="utf-8",
        )
        report = self.run_selftest()
        item = self.checks(report)["watchpet"]
        self.assertEqual(item["status"], "pass")
        self.assertIn("last check: status=up", item["detail"])
        self.assertIn("port=8099", item["detail"])
        self.assertNotIn("DO_NOT_SHOW", item["detail"])


class ModelPeerVoiceCheckTests(SelfTestBase):
    def test_model_check_reports_loaded_file_only_and_missing(self):
        report = self.run_selftest()
        item = self.checks(report)["model_load"]
        self.assertEqual(item["status"], "fail")
        self.assertIn("no GGUF model", item["detail"])

        models = self.root / "models"
        models.mkdir()
        (models / "test.gguf").write_bytes(b"fake model")
        report = self.run_selftest()
        item = self.checks(report)["model_load"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("1 GGUF model file(s)", item["detail"])
        self.assertIn("not answering", item["detail"])

        with local_http(
            {"/v1/models": (200, {"data": [{"id": "test-model"}]})}
        ) as port:
            report = self.run_selftest(model_port=port)
            item = self.checks(report)["model_load"]
            self.assertEqual(item["status"], "pass")
            self.assertIn("loaded 1 model", item["detail"])
            self.assertNotIn("test-model", item["detail"])

    def test_model_check_rejects_invalid_reply(self):
        with local_http({"/v1/models": (200, "not json")}) as port:
            report = self.run_selftest(model_port=port)
            item = self.checks(report)["model_load"]
            self.assertEqual(item["status"], "fail")
            self.assertIn("invalid response", item["detail"])

    def test_lan_url_filter_matches_fleet_policy(self):
        for url in (
            "http://127.0.0.1:8776",
            "http://localhost:8776",
            "http://192.168.1.20:8776",
            "http://10.0.0.5:8776",
            "http://desk.local:8776",
            "http://desk:8776",
        ):
            self.assertTrue(termux_selftest._is_lan_url(url), url)
        for url in (
            "http://8.8.8.8:8776",
            "https://example.com",
            "http://169.254.169.254/latest/meta-data",
            "ftp://192.168.1.2",
            "",
            "not a url",
        ):
            self.assertFalse(termux_selftest._is_lan_url(url), url)

    def test_default_http_get_pins_the_resolved_lan_address(self):
        opened = []

        class FakeResponse:
            status = 200

            def read(self, limit):
                return b"{\"ok\": true}"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class FakeOpener:
            def open(self, request, timeout=None):
                opened.append((request.full_url, timeout))
                return FakeResponse()

        url = "http://desk.local:8776/health"
        with patch.object(termux_selftest, "resolve_lan_url", return_value="192.168.1.5") as resolve, patch.object(
            termux_selftest, "pinned_http_opener", return_value=FakeOpener()
        ) as pinned:
            status, body = termux_selftest._http_get(url, 3.0, {"X-Test": "1"})
        self.assertEqual(status, 200)
        self.assertIn(b"ok", body)
        resolve.assert_called_once_with(url)
        self.assertEqual(pinned.call_args.args[0], "192.168.1.5")
        self.assertEqual(opened, [(url, 3.0)])
        with patch.object(termux_selftest, "resolve_lan_url", return_value=None), patch.object(
            termux_selftest, "pinned_http_opener"
        ) as pinned:
            with self.assertRaises(ValueError):
                termux_selftest._http_get(url, 3.0, {})
        pinned.assert_not_called()

    def test_peer_check_uses_lan_token_without_printing_it(self):
        secret = "FAKE_PEER_TOKEN_987654"

        def info(headers):
            if headers.get("Authorization") != "Bearer " + secret:
                return 401, {"error": "bad token"}
            return 200, {"models": ["test-model"]}

        registry = self.root / ".offgrid" / "fleet.json"
        registry.parent.mkdir(parents=True)
        with local_http({"/fleet/info": info}) as port:
            registry.write_text(
                json.dumps(
                    {
                        "peers": [
                            {
                                "name": "desk",
                                "url": f"http://127.0.0.1:{port}",
                                "token": secret,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            env = self.make_env()
            report = self.run_selftest(env)
            item = self.checks(report)["peer"]
            self.assertEqual(item["status"], "pass")
            self.assertIn("1 of 1 peer(s) answered", item["detail"])
            self.assertNotIn(secret, json.dumps(report))
            self.assertNotIn("test-model", item["detail"])

            # A wrong token must be reported without exposing either token.
            registry.write_text(
                json.dumps(
                    {
                        "peers": [
                            {
                                "name": "desk",
                                "url": f"http://127.0.0.1:{port}",
                                "token": "WRONG_PEER_TOKEN_111111",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            report = self.run_selftest(env)
            item = self.checks(report)["peer"]
            self.assertEqual(item["status"], "warn")
            self.assertIn("token refused", item["detail"])
            self.assertNotIn("WRONG_PEER_TOKEN_111111", json.dumps(report))

    def test_peer_skips_missing_registry_and_rejects_public_url_without_calling(self):
        report = self.run_selftest()
        self.assertEqual(self.checks(report)["peer"]["status"], "skip")
        self.assertIn("no fleet peer registry", self.checks(report)["peer"]["detail"])

        registry = self.root / ".offgrid" / "fleet.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(
            json.dumps(
                {
                    "peers": [
                        {"name": "public", "url": "http://8.8.8.8:8776", "token": "FAKE_PUBLIC_TOKEN_123"}
                    ]
                }
            ),
            encoding="utf-8",
        )
        calls = []

        def open_url(url, timeout, headers):
            calls.append(url)
            if "8.8.8.8" in url:
                raise AssertionError("public URL must not be contacted")
            return 503, b""

        report = self.run_selftest(open_url=open_url)
        item = self.checks(report)["peer"]
        self.assertEqual(item["status"], "warn")
        self.assertIn("skipped non-LAN", item["detail"])
        self.assertNotIn("8.8.8.8", " ".join(calls))

    def test_voice_helper_ready_not_ready_refused_and_invalid(self):
        secret = "FAKE_VOICE_SECRET_333333"
        env = self.make_env(OFFGRID_STUDIO_KEY=secret)
        # Local loopback replies can take longer than 0.2 s when the test
        # runner is under heavy parallel load; do not turn a slow reply into
        # the "not running" skip result.  Extend the timeout only for the
        # voice health request so the closed-port checks stay fast.
        voice_timeout = 10.0

        def open_url_for(port, *, refuse=False):
            target = "http://127.0.0.1:%d/health" % port

            def open_url(url, timeout, headers):
                if url == target:
                    if refuse:
                        raise ConnectionRefusedError("voice helper is not running")
                    timeout = max(timeout, voice_timeout)
                return termux_selftest._http_get(url, timeout, headers)

            return open_url

        with local_http(
            {
                "/health": (
                    200,
                    {
                        "ok": True,
                        "backend": "sherpa-onnx",
                        "tts": {"ok": True, "backend": "local-tts"},
                    },
                )
            }
        ) as port:
            report = self.run_selftest(
                env, voice_port=port, open_url=open_url_for(port)
            )
            item = self.checks(report)["voice_helper"]
            self.assertEqual(item["status"], "pass")
            self.assertIn("sherpa-onnx", item["detail"])
            self.assertIn("local-tts", item["detail"])

        with local_http(
            {
                "/health": (
                    200,
                    {
                        "ok": True,
                        "backend": "sherpa-onnx",
                        "tts": {"ok": False, "detail": "no tts " + secret},
                    },
                )
            }
        ) as port:
            report = self.run_selftest(
                env, voice_port=port, open_url=open_url_for(port)
            )
            item = self.checks(report)["voice_helper"]
            self.assertEqual(item["status"], "warn")
            self.assertIn("reply speech is not ready", item["detail"])
            self.assertNotIn(secret, item["detail"])
            self.assertIn("[redacted]", item["detail"])

        with local_http(
            {
                "/health": (
                    200,
                    {"ok": False, "detail": "wake model missing " + secret},
                )
            }
        ) as port:
            report = self.run_selftest(
                env, voice_port=port, open_url=open_url_for(port)
            )
            item = self.checks(report)["voice_helper"]
            self.assertEqual(item["status"], "warn")
            self.assertIn("not ready", item["detail"])
            self.assertNotIn(secret, item["detail"])

        port = closed_port()
        report = self.run_selftest(
            env, voice_port=port, open_url=open_url_for(port, refuse=True)
        )
        item = self.checks(report)["voice_helper"]
        self.assertEqual(item["status"], "skip")
        self.assertIn("not running", item["detail"])

        with local_http({"/health": (200, "not json")}) as port:
            report = self.run_selftest(
                env, voice_port=port, open_url=open_url_for(port)
            )
            self.assertEqual(self.checks(report)["voice_helper"]["status"], "fail")


class SecretAndCliTests(SelfTestBase):
    def test_secrets_from_env_key_file_fleet_and_headers_are_redacted(self):
        key_secret = "FAKE_KEY_SECRET_ALPHA123"
        env_secret = "FAKE_ENV_SECRET_BETA456"
        peer_secret = "FAKE_PEER_SECRET_GAMMA789"
        self.make_key(secret=key_secret)
        registry = self.root / ".offgrid" / "fleet.json"
        registry.parent.mkdir(parents=True)
        registry.write_text(
            json.dumps(
                {
                    "peers": [
                        {
                            "name": "desk",
                            "url": "http://8.8.8.8:8776",
                            "token": peer_secret,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        env = self.make_env(OFFGRID_FLEET_TOKEN=env_secret)
        with local_http(
            {
                "/health": (
                    200,
                    {
                        "ok": False,
                        "detail": f"{key_secret} {env_secret} {peer_secret}",
                    },
                )
            }
        ) as port:
            report = self.run_selftest(env, voice_port=port)
            text = json.dumps(report)
            for secret in (key_secret, env_secret, peer_secret):
                self.assertNotIn(secret, text, secret)
            self.assertIn("[redacted]", self.checks(report)["voice_helper"]["detail"])

        with patch.dict(os.environ, env, clear=True):
            check = termux_selftest.SelfTest(
                self.root, home=self.home, environ=env, timeout=0.2
            )
        redacted = check.redact(
            "Authorization: Bearer abc.def.ghi?token=rawvalue&key=another FAKE"
        )
        self.assertNotIn("abc.def.ghi", redacted)
        self.assertNotIn("rawvalue", redacted)
        self.assertNotIn("another", redacted)

    def test_cli_help_is_read_only_and_lists_options(self):
        before = sorted(self.home.rglob("*"))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in (
            "--root",
            "--port",
            "--voice-port",
            "--timeout",
            "--scheme",
            "--json",
        ):
            self.assertIn(option, result.stdout)
        self.assertIn("read-only", result.stdout.lower())
        self.assertEqual(sorted(self.home.rglob("*")), before)

    @unittest.skipUnless(os.name == "posix", "executable bit")
    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK), SCRIPT)

    def test_cli_json_report_runs_read_only_and_returns_expected_exit(self):
        models = self.root / "models"
        models.mkdir()
        (models / "tiny.gguf").write_bytes(b"dummy")
        env = self.make_env()
        with local_http(
            {"/health": (200, {"status": "ok", "app": "OffGrid Studio"})}
        ) as port:
            before = sorted(
                str(path.relative_to(self.root))
                for path in self.root.rglob("*")
            )
            home_before = sorted(
                str(path.relative_to(self.home))
                for path in self.home.rglob("*")
            )
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--root",
                    str(self.root),
                    "--home",
                    str(self.home),
                    "--port",
                    str(port),
                    "--voice-port",
                    str(closed_port()),
                    "--model-port",
                    str(closed_port()),
                    "--timeout",
                    "0.4",
                    "--json",
                ],
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            after = sorted(
                str(path.relative_to(self.root)) for path in self.root.rglob("*")
            )
            home_after = sorted(
                str(path.relative_to(self.home)) for path in self.home.rglob("*")
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema"], termux_selftest.REPORT_SCHEMA)
        self.assertEqual([item["id"] for item in report["checks"]], CHECK_IDS)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["port"]["status"], "pass")
        self.assertEqual(checks["health"]["status"], "pass")
        self.assertEqual(checks["battery_source"]["status"], "pass")
        self.assertEqual(checks["model_load"]["status"], "warn")
        self.assertEqual(checks["peer"]["status"], "skip")
        self.assertEqual(checks["voice_helper"]["status"], "skip")
        self.assertEqual(report["overall"], "warn")
        self.assertEqual(before, after)
        self.assertEqual(home_before, home_after)
        self.assertNotIn("__pycache__", after)

    def test_cli_reports_missing_root_and_bad_arguments_without_traceback(self):
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.root / "missing"),
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("--root is not a directory", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), "--port", "0"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--port must be between 1 and 65535", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root), "--timeout", "nan"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--timeout", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
