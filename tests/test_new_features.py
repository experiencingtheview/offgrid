"""Integration checks for live reload, pairing, camera, tour and idle wiring."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from offgrid.cli import main
from offgrid.config import Config
from offgrid.home_cli import _home_menu
from offgrid.homestead import build_plan, save_plan
from offgrid.keyrotation import KeyRotator
from offgrid.maintenance import MaintenanceReport, Maintainer
from offgrid.pairing import PairingError, PairingService
from offgrid.self_improve import Request, SelfImprover
from offgrid.ui import UI
from offgrid.workspace import Workspace


class FakeProvider:
    def health(self):
        return True, "ok, model 'fake'"

    def models(self):
        return ["fake"]


class FakeGate:
    def __init__(self, idle, reason="user activity 2 min ago"):
        self._idle = bool(idle)
        self._reason = reason
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return {"idle": self._idle, "reason": self._reason}


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class PairingRotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), verbose=0, color=False)

    def test_rotation_revokes_paired_devices_and_pending_codes(self):
        service = PairingService(self.config)
        code = service.create_code("Phone")["code"]
        claimed = service.claim(code, "My phone")
        token = claimed["token"]
        self.assertIsNotNone(service.authenticate(token))
        pending = service.create_code("Laptop")["code"]

        report = KeyRotator(self.config).rotate(reason="button", unlock=True)

        self.assertEqual(report["reset"]["pairing_devices_cleared"], 2)
        self.assertTrue(report["live_reload"])
        self.assertIn("paired devices", report["note"])
        fresh = PairingService(self.config)
        self.assertEqual(fresh.devices(), [])
        self.assertIsNone(fresh.authenticate(token))
        with self.assertRaises(PairingError):
            fresh.claim(pending, "Laptop")


class IdleMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root), verbose=0, color=False, command_policy="deny"
        )
        self.improver = SelfImprover(
            Workspace(str(self.root)), self.config, None, UI(self.config)
        )

    def maintainer(self, gate):
        return Maintainer(
            Workspace(str(self.root)),
            self.config,
            self.improver,
            provider=FakeProvider(),
            provider_error="",
            ui=UI(self.config),
            retention_days=0,
            keep=0,
            idle_only=True,
            idle_gate=gate,
        )

    def test_busy_gate_skips_improvement_but_housekeeping_runs(self):
        gate = FakeGate(False, "user activity 2 min ago")
        maintainer = self.maintainer(gate)
        with mock.patch.object(self.improver, "propose") as propose:
            report = maintainer.run_once(improve=True)

        self.assertTrue(report.healthy, report.as_dict())
        propose.assert_not_called()
        self.assertEqual(
            report.improvement_skipped, "not idle: user activity 2 min ago"
        )
        self.assertGreaterEqual(gate.calls, 1)

    def test_idle_gate_allows_improvement(self):
        request = Request(
            Path("/tmp/unused"),
            {"id": "new", "state": "pending", "summary": "x", "files": []},
        )
        gate = FakeGate(True, "no recent user activity and load is low")
        maintainer = self.maintainer(gate)
        with mock.patch.object(
            self.improver, "propose", return_value=request
        ) as propose:
            report = maintainer.run_once(improve=True)

        propose.assert_called_once()
        self.assertIs(report.improvement, request)
        self.assertEqual(report.improvement_skipped, "")

    def test_cli_maintain_idle_only_flag_is_passed_to_maintainer(self):
        captured = {}

        class FakeMaintainer:
            def __init__(self, *args, **kwargs):
                captured.update(kwargs)
                self.ui = kwargs.get("ui")

            def run_once(self, improve=False):
                captured["improve"] = improve
                return MaintenanceReport(timestamp=time.time())

        with mock.patch("offgrid.maintenance.Maintainer", FakeMaintainer), mock.patch(
            "offgrid.cli.open_provider", return_value=FakeProvider()
        ):
            code, out, err = run_cli(
                [
                    "maintain",
                    "--once",
                    "--improve",
                    "--idle-only",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, err + out)
        self.assertTrue(captured.get("idle_only"))
        self.assertTrue(captured.get("improve"))


class HomeNewCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), verbose=0, color=False)

    def test_welcome_cli_saves_plan_with_scripted_input(self):
        with mock.patch(
            "builtins.input", side_effect=["", "2", "Road Rig", ""]
        ):
            code, out, err = run_cli(
                ["home", "welcome", "--workspace", str(self.root), "--no-color"]
            )
        self.assertEqual(code, 0, err + out)
        self.assertTrue((self.root / ".offgrid" / "home.json").is_file())
        self.assertIn("Saved", out)
        self.assertIn("To undo", out)

    def test_pair_cli_code_devices_dictation_revoke_and_status(self):
        code, out, err = run_cli(
            [
                "home",
                "pair",
                "code",
                "My phone",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        payload = json.loads(out)
        service = PairingService(self.config)
        claimed = service.claim(payload["code"], "My phone")
        device_id = claimed["device_id"]
        token = claimed["token"]

        code, out, err = run_cli(
            [
                "home",
                "pair",
                "devices",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        devices = json.loads(out)["devices"]
        self.assertEqual([item["id"] for item in devices], [device_id])
        self.assertNotIn(token, out)

        service.add_dictation(device_id, "buy fence wire", device_name="My phone")
        code, out, err = run_cli(
            [
                "home",
                "pair",
                "dictation",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        data = json.loads(out)
        self.assertEqual(data["count"], 1)
        self.assertIn("buy fence wire", json.dumps(data))

        code, out, err = run_cli(
            [
                "home",
                "pair",
                "dictation",
                "clear",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        self.assertEqual(json.loads(out)["cleared"], 1)

        code, out, err = run_cli(
            [
                "home",
                "pair",
                "revoke",
                device_id,
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        self.assertTrue(json.loads(out)["revoked"])
        self.assertIsNone(service.authenticate(token))

        code, out, err = run_cli(
            [
                "home",
                "pair",
                "status",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, err + out)
        status = json.loads(out)
        self.assertEqual(status["devices"], 0)
        self.assertFalse(status["footage_sharing"])

    def test_pair_serve_cli_uses_server_and_stops_on_lockdown(self):
        instances = []

        class FakeServer:
            def __init__(self, service, port=None, share_footage=False):
                self.service = service
                self.port = port
                self.share_footage = share_footage
                self.started = False
                self.stopped = False
                instances.append(self)

            def start(self, host="0.0.0.0"):
                self.started = True
                self.host = host
                return 8899

            def stop(self):
                self.stopped = True

        with mock.patch("offgrid.pairing.PairingServer", FakeServer), mock.patch(
            "offgrid.keyrotation.SecurityGuard.locked_down",
            side_effect=[False, True, True],
        ):
            code, out, err = run_cli(
                [
                    "home",
                    "pair",
                    "serve",
                    "--port",
                    "8899",
                    "--share-footage",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, out + err)
        server = instances[-1]
        self.assertTrue(server.started)
        self.assertTrue(server.stopped)
        self.assertTrue(server.share_footage)
        self.assertIn("8899", out)
        self.assertIn("HTTP is not encrypted", out)
        self.assertIn("lockdown stopped", out)

    def test_pair_serve_refuses_when_locked_down(self):
        with mock.patch(
            "offgrid.keyrotation.SecurityGuard.locked_down", return_value=True
        ):
            code, out, err = run_cli(
                [
                    "home",
                    "pair",
                    "serve",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("lockdown", (out + err).lower())

    def test_camera_check_and_watch_cli(self):
        with mock.patch("offgrid.camera.shutil.which", return_value="/usr/bin/ffmpeg"):
            code, out, err = run_cli(
                [
                    "home",
                    "camera",
                    "check",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertTrue(data["ready"])
        self.assertEqual(data["tool"], "/usr/bin/ffmpeg")

        with mock.patch("offgrid.camera.shutil.which", return_value=None):
            code, out, err = run_cli(
                [
                    "home",
                    "camera",
                    "check",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ready"])

        summary = {
            "tool": "/usr/bin/ffmpeg",
            "device": "/dev/video0",
            "platform": "linux",
            "frames": 3,
            "events": 1,
            "incidents": [
                {"id": 1, "at": 100.0, "changed_fraction": 0.5, "clip": True}
            ],
            "notices": 1,
            "failures": 0,
            "stopped_reason": "max_events",
            "errors": [],
            "note": "note",
            "ledger_created": False,
        }
        captured = {}

        def fake_watch(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return summary

        with mock.patch("offgrid.camera.watch_camera", fake_watch):
            code, out, err = run_cli(
                [
                    "home",
                    "camera",
                    "watch",
                    "--seconds",
                    "5",
                    "--record-seconds",
                    "0",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertEqual(data["action"], "camera")
        self.assertEqual(data["subaction"], "watch")
        self.assertEqual(data["events"], 1)
        self.assertEqual(captured["kwargs"]["seconds"], 5.0)
        self.assertEqual(captured["kwargs"]["record_seconds"], 0.0)
        self.assertIsNotNone(captured["kwargs"]["ledger"])
        self.assertTrue(
            (self.root / ".offgrid" / "evidence" / "ledger.db").is_file()
        )

    def test_home_status_reports_ready_pairing_and_footage_share(self):
        save_plan(
            self.root / ".offgrid" / "home.json",
            build_plan("motorhome", name="Rig"),
        )
        code, out, err = run_cli(
            [
                "home",
                "status",
                "--json",
                "--workspace",
                str(self.root),
                "--no-color",
            ]
        )
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertIn("phone_pairing", data["ready_modules"])
        self.assertIn("footage_share", data["ready_modules"])
        self.assertNotIn("phone_pairing", data["wanted_planned_modules"])
        self.assertNotIn("footage_share", data["wanted_planned_modules"])
        self.assertIn("cameras", data["wanted_planned_modules"])
        self.assertEqual(data["pairing"]["devices"], 0)
        self.assertFalse((self.root / ".offgrid" / "pairing").exists())


class HomeMenuNewOptionsTests(unittest.TestCase):
    def test_menu_dispatches_welcome_pair_and_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(workspace=str(root), color=False, verbose=0)
            ui = UI(config)
            workspace = Workspace(root)
            answers = iter(["17", "18", "3", "0", "19", "n", "0"])
            calls = []
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = _home_menu(
                    config,
                    ui,
                    workspace,
                    ask=lambda _prompt: next(answers),
                    runner=lambda argv: calls.append(list(argv)) or 0,
                    search=lambda _query: [],
                )
            self.assertEqual(code, 0)
            text = output.getvalue()
            self.assertIn("17. Start the guided first-run tour", text)
            self.assertIn("18. Pair a phone or laptop", text)
            self.assertIn("19. Check or watch a local camera", text)
            self.assertEqual(calls[0][:2], ["home", "welcome"])
            self.assertEqual(calls[1][:3], ["home", "pair", "devices"])
            self.assertEqual(calls[2][:3], ["home", "camera", "check"])


if __name__ == "__main__":
    unittest.main()
