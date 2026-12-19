"""CLI coverage for HTTPS Studio, fleet doctor, Wake-on-LAN and MAC saving."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from offgrid import cli
from offgrid.config import Config
from offgrid.fleet import Fleet
from offgrid.studio_tls import StudioTlsError


class _FakeRunner:
    def __init__(self, config, workspace):
        self.config = config
        self.workspace = workspace

    def info(self):
        return {
            "app": "OffGrid Studio",
            "workspace": str(self.workspace.root),
            "endpoint": "http://127.0.0.1:8080/v1",
            "model": "fake",
            "agents": [
                {"key": "coder", "name": "coder", "title": "writes", "custom": False}
            ],
            "warnings": [],
        }


class _FakeTLS:
    fingerprint = "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99"


def _fake_server(instances, fail=None):
    class FakeServer:
        def __init__(self, host, port, runner, **kwargs):
            if fail is not None:
                raise fail
            self.host = host
            self.port = port
            self.runner = runner
            self.kwargs = kwargs
            self.tls = _FakeTLS() if kwargs.get("https") else None
            scheme = "https" if kwargs.get("https") else "http"
            self.url = f"{scheme}://127.0.0.1:8099/"
            self.stopped = False
            instances.append(self)

        def serve_forever(self):
            return None

        def stop(self):
            self.stopped = True

    return FakeServer


class StudioHttpsCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _studio_args(self, *extra):
        return cli.build_parser().parse_args(
            [
                "studio",
                "--no-open",
                "--no-color",
                "--workspace",
                str(self.root),
                *extra,
            ]
        )

    def _run_studio(self, args, *, fail=None, env=None):
        instances = []
        out = StringIO()
        err = StringIO()
        patches = [
            mock.patch("offgrid.studio.StudioRunner", _FakeRunner),
            mock.patch("offgrid.studio.StudioServer", _fake_server(instances, fail)),
        ]
        with patches[0], patches[1]:
            if env is not None:
                with mock.patch.dict(os.environ, env, clear=False):
                    with redirect_stdout(out), redirect_stderr(err):
                        code = cli.cmd_studio(args)
            else:
                with redirect_stdout(out), redirect_stderr(err):
                    code = cli.cmd_studio(args)
        return code, out.getvalue(), err.getvalue(), instances

    def test_parser_exposes_https_options(self):
        args = cli.build_parser().parse_args(
            ["studio", "--https", "--tls-address", "192.168.1.5"]
        )
        self.assertTrue(args.https)
        self.assertEqual(args.tls_address, "192.168.1.5")

    def test_https_passes_options_and_prints_fingerprint_and_warning(self):
        code, out, err, instances = self._run_studio(
            self._studio_args("--https", "--tls-address", "192.168.1.5")
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(instances), 1)
        server = instances[0]
        self.assertTrue(server.kwargs["https"])
        self.assertEqual(server.kwargs["tls_address"], "192.168.1.5")
        self.assertTrue(server.stopped)
        self.assertIn("https: on", out)
        self.assertIn("certificate SHA-256 " + _FakeTLS.fingerprint, out)
        self.assertIn("certificate warning", out.lower())
        self.assertNotIn("PRIVATE KEY", out)

    def test_https_env_enables_https(self):
        code, out, err, instances = self._run_studio(
            self._studio_args(), env={"OFFGRID_STUDIO_HTTPS": "yes"}
        )
        self.assertEqual(code, 0, out + err)
        self.assertTrue(instances[0].kwargs["https"])
        self.assertEqual(instances[0].kwargs["tls_address"], "")

    def test_plain_http_keeps_old_constructor_call(self):
        code, out, err, instances = self._run_studio(self._studio_args())
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("https", instances[0].kwargs)
        self.assertNotIn("https: on", out)

    def test_studio_tls_error_is_reported_without_traceback(self):
        code, out, err, _ = self._run_studio(
            self._studio_args("--https"), fail=StudioTlsError("openssl is missing")
        )
        self.assertEqual(code, 1)
        self.assertIn("openssl is missing", err)
        self.assertNotIn("Traceback", err)


class FleetCliNewFeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mac = "AA:BB:CC:DD:EE:FF"

    def _args(self, *extra):
        return cli.build_parser().parse_args(
            ["fleet", *extra, "--workspace", str(self.root), "--no-color"]
        )

    def _run(self, args):
        out = StringIO()
        err = StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.cmd_fleet(args)
        return code, out.getvalue(), err.getvalue()

    def _fleet(self):
        config = Config(workspace=str(self.root), color=False, verbose=0)
        return Fleet(config).load()

    def test_parser_exposes_doctor_wake_and_mac_options(self):
        parser = cli.build_parser()
        doctor = parser.parse_args(["fleet", "doctor", "--no-chat", "--json"])
        self.assertEqual(doctor.action, "doctor")
        self.assertTrue(doctor.no_chat)
        self.assertTrue(doctor.json)
        add = parser.parse_args(
            ["fleet", "add", "desk", "http://192.168.1.20:8776", "--mac", self.mac]
        )
        self.assertEqual(add.mac, self.mac)
        self.assertIn("set-mac", parser.parse_args(["fleet", "set-mac"]).action)
        self.assertIn("wake", parser.parse_args(["fleet", "wake"]).action)

    def test_add_saves_and_normalizes_mac(self):
        args = self._args(
            "add",
            "desk",
            "http://192.168.1.20:8776",
            "shared-token",
            "--mac",
            "aa-bb-cc-dd-ee-ff",
        )
        with mock.patch("offgrid.fleet.Fleet.ping", return_value=True):
            code, out, err = self._run(args)
        self.assertEqual(code, 0, out + err)
        peers = self._fleet().peers
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0].mac, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(peers[0].token, "shared-token")
        self.assertIn("desk answers", out)

    def test_add_rejects_invalid_mac(self):
        args = self._args(
            "add",
            "desk",
            "http://192.168.1.20:8776",
            "--mac",
            "ff:ff:ff:ff:ff:ff",
        )
        code, out, err = self._run(args)
        self.assertEqual(code, 2, out + err)
        self.assertIn("MAC", err)
        self.assertEqual(self._fleet().peers, [])

    def test_set_mac_updates_registered_peer_and_rejects_unknown_peer(self):
        self._fleet().add("desk", "http://192.168.1.20:8776", token="shared")
        code, out, err = self._run(self._args("set-mac", "desk", "AA-BB-CC-DD-EE-FF"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self._fleet().peers[0].mac, "aa:bb:cc:dd:ee:ff")
        self.assertIn("saved wake MAC", out)

        code, out, err = self._run(
            self._args("set-mac", "ghost", "AA-BB-CC-DD-EE-FF")
        )
        self.assertEqual(code, 2)
        self.assertIn("no peer named", err)

    def test_wake_json_and_human_output(self):
        self._fleet().add(
            "desk", "http://192.168.1.20:8776", token="shared", mac=self.mac
        )
        report = {
            "name": "desk",
            "ok": True,
            "mac": "aa:bb:cc:dd:ee:ff",
            "target": "255.255.255.255",
            "port": 9,
            "sent": 3,
        }
        with mock.patch("offgrid.fleet.Fleet.wake_peer", return_value=report) as wake:
            code, out, err = self._run(
                self._args("wake", "desk", "--timeout", "0.25", "--json")
            )
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertEqual(payload["action"], "wake")
        self.assertEqual(payload["name"], "desk")
        self.assertTrue(payload["ok"])
        self.assertEqual(wake.call_args.kwargs["timeout"], 0.25)

        with mock.patch("offgrid.fleet.Fleet.wake_peer", return_value=report):
            code, out, err = self._run(self._args("wake", "desk"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("sent 3 Wake-on-LAN packet(s) to desk", out)

    def test_wake_failure_and_missing_mac_return_one(self):
        self._fleet().add(
            "desk", "http://192.168.1.20:8776", token="shared", mac=self.mac
        )
        failed = {
            "name": "desk",
            "ok": False,
            "error": "network is unreachable",
            "sent": 0,
        }
        with mock.patch("offgrid.fleet.Fleet.wake_peer", return_value=failed):
            code, out, err = self._run(self._args("wake", "desk"))
        self.assertEqual(code, 1, out + err)
        self.assertIn("network is unreachable", out)

        self._fleet().remove("desk")
        self._fleet().add("desk2", "http://192.168.1.21:8776", token="shared")
        code, out, err = self._run(self._args("wake", "desk2"))
        self.assertEqual(code, 1, out + err)
        self.assertIn("no MAC saved", err)

        code, out, err = self._run(self._args("wake"))
        self.assertEqual(code, 2)

    def test_doctor_passes_flags_and_formats_json_or_text(self):
        self._fleet().add("desk", "http://192.168.1.20:8776", token="shared")
        report = {
            "ok": True,
            "summary": "all checks passed",
            "checks": [
                {"id": "fleet_enabled", "ok": True, "detail": "fleet routing is on"}
            ],
            "peers": [],
        }
        with mock.patch(
            "offgrid.fleet_doctor.run_fleet_doctor", return_value=report
        ) as doctor:
            code, out, err = self._run(
                self._args(
                    "doctor", "--fleet", "--no-chat", "--json", "--timeout", "4"
                )
            )
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        passed_config = doctor.call_args.args[0]
        self.assertTrue(passed_config.fleet)
        self.assertFalse(doctor.call_args.kwargs["small_chat"])
        self.assertEqual(doctor.call_args.kwargs["timeout"], 4.0)

        with mock.patch(
            "offgrid.fleet_doctor.run_fleet_doctor", return_value=report
        ):
            code, out, err = self._run(self._args("doctor"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("Fleet doctor: OK", out)
        self.assertIn("all checks passed", out)

    def test_doctor_failure_returns_one_without_hiding_hint(self):
        failed = {
            "ok": False,
            "summary": "1 check(s) failed",
            "checks": [
                {
                    "id": "fleet_enabled",
                    "ok": False,
                    "detail": "fleet routing is off",
                    "hint": "turn on fleet with --fleet",
                }
            ],
            "peers": [],
        }
        with mock.patch(
            "offgrid.fleet_doctor.run_fleet_doctor", return_value=failed
        ) as doctor:
            code, out, err = self._run(self._args("doctor"))
        self.assertEqual(code, 1, out + err)
        self.assertIn("Fleet doctor: FAIL", out)
        self.assertIn("turn on fleet with --fleet", out)
        self.assertFalse(doctor.call_args.args[0].fleet)


if __name__ == "__main__":
    unittest.main()
