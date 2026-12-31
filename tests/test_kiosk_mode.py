"""Boot-into-OffGrid kiosk mode: phone tier, home hub tier and gate checks."""

import io
import json
import os
import shlex
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli, kiosk_cli, kiosk_mode
from offgrid.control_center import ControlCenterApp
from offgrid.kiosk_mode import KioskError

REPO_ROOT = Path(__file__).resolve().parent.parent


class TempWorkspaceCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="offgrid-kiosk-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def state_file(self, name):
        return self.root / ".offgrid" / "kiosk" / name


class PhoneKioskPolicyTests(TempWorkspaceCase):
    def test_defaults_include_required_companions_and_unverified_lockdown_is_honest(self):
        payload = kiosk_mode.setup_phone(self.root)

        self.assertTrue(payload["enabled"])
        self.assertFalse(payload["lock_task"])
        self.assertFalse(payload["home_launcher"])
        self.assertTrue(payload["allowlist_ok"])
        self.assertEqual(payload["missing_companions"], [])
        self.assertIn("Android lock task is not enabled", payload["escape_paths"])
        self.assertIn("OffGrid is not set as the home launcher", payload["escape_paths"])
        self.assertIn("settings", " ".join(payload["escape_paths"]).lower())
        self.assertIn("not locked down yet", payload["plain"])
        for name in ("OffGrid Command Center", "Meshtastic", "MeshCore", "ATAK"):
            self.assertIn(name, payload["allowlist"])

        confirmed = kiosk_mode.setup_phone(
            self.root, lock_task=True, home_launcher=True, escape_paths_closed=True
        )
        self.assertTrue(confirmed["lock_task"])
        self.assertEqual(confirmed["escape_paths"], [])
        self.assertIn("opens full screen", confirmed["plain"])

    def test_confirm_lockdown_keeps_allowlist_and_records_owner_check(self):
        kiosk_mode.setup_phone(self.root)
        payload = kiosk_mode.confirm_lockdown(self.root)
        self.assertEqual(payload["escape_paths"], [])
        self.assertTrue(payload["lock_task"])
        self.assertTrue(payload["home_launcher"])
        state = json.loads(self.state_file("kiosk.json").read_text(encoding="utf-8"))
        self.assertIn("lockdown_confirmed_at", state["phone"])
        self.assertEqual(len(state["phone"]["allowlist"]), 4)

    def test_companion_allowlist_is_required_and_escape_paths_are_refused(self):
        with self.assertRaisesRegex(KioskError, "ATAK"):
            kiosk_mode.validate_allowlist(
                [
                    {"name": "OffGrid Command Center", "kind": "offgrid"},
                    {"name": "Meshtastic", "kind": "companion"},
                    {"name": "MeshCore", "kind": "companion"},
                ]
            )
        for bad in (
            "Settings",
            "Pixel Launcher",
            "Play Store",
            "System UI",
            "Google Chrome",
            "Files by Google",
            "Phone by Google",
            "Termux",
            "com.android.settings",
            "com.android.launcher3",
            {"name": "Guess", "package": "com.android.chrome"},
            {"name": "Guess", "package": "com.google.android.documentsui"},
        ):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(KioskError, "escape path"):
                    kiosk_mode.validate_allowlist(kiosk_mode.default_allowlist() + [bad])

    def test_setup_phone_refuses_escape_extra_and_non_loopback_url(self):
        with self.assertRaisesRegex(KioskError, "escape path"):
            kiosk_mode.setup_phone(self.root, allow_extra=["Settings"])
        with self.assertRaisesRegex(KioskError, "loopback"):
            kiosk_mode.setup_phone(self.root, url="http://192.168.1.20:8098/")
        with self.assertRaisesRegex(KioskError, "loopback"):
            kiosk_mode.setup_phone(self.root, url="http://user:pass@127.0.0.1:8098/")

    def test_open_escape_flags_are_reported_and_disable_keeps_state(self):
        kiosk_mode.setup_phone(self.root)
        payload = kiosk_mode.phone_status(self.root)
        self.assertIn("Android lock task is not enabled", " ".join(payload["escape_paths"]))
        self.assertIn("not locked down yet", payload["plain"])
        kiosk_mode.confirm_lockdown(self.root)
        self.assertEqual(kiosk_mode.phone_status(self.root)["escape_paths"], [])

        kiosk_mode.setup_phone(self.root)
        disabled = kiosk_mode.disable_phone_kiosk(self.root)
        self.assertFalse(disabled["enabled"])
        self.assertTrue(self.state_file("kiosk.json").is_file())
        self.assertIn("allowlist", self.state_file("kiosk.json").read_text(encoding="utf-8"))

    def test_uninstall_plan_is_reversible_and_keeps_user_data(self):
        steps = "\n".join(kiosk_mode.uninstall_plan())
        self.assertIn("termux_kiosk.sh uninstall", steps)
        self.assertIn("Chats, models, keys and backups stay in place", steps)
        self.assertIn("remove-active-admin", steps)
        self.assertIn("Home app", steps)


class ExitPinLockoutTests(TempWorkspaceCase):
    def test_exit_pin_lockout_blocks_correct_code_until_backoff_ends(self):
        kiosk_mode.set_exit_credentials(self.root, pin="2468")
        for index in range(4):
            result = kiosk_mode.verify_exit(self.root, pin="0000", clock=lambda: 100.0)
            self.assertFalse(result["ok"])
            self.assertFalse(result["locked"])
            self.assertEqual(result["remaining_attempts"], 4 - index)
        fifth = kiosk_mode.verify_exit(self.root, pin="0000", clock=lambda: 100.0)
        self.assertTrue(fifth["locked"])
        self.assertEqual(fifth["retry_after_seconds"], 30.0)

        blocked = kiosk_mode.verify_exit(self.root, pin="2468", clock=lambda: 110.0)
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["locked"])
        self.assertEqual(blocked["retry_after_seconds"], 20.0)

        allowed = kiosk_mode.verify_exit(self.root, pin="2468", clock=lambda: 131.0)
        self.assertTrue(allowed["ok"])
        self.assertFalse(allowed["locked"])

        raw = self.state_file("kiosk.json").read_text(encoding="utf-8")
        pin_record = json.loads(raw)["exit"]["pin"]
        self.assertEqual(set(pin_record), {"algorithm", "iterations", "salt", "hash"})
        self.assertEqual(pin_record["algorithm"], "pbkdf2_sha256")
        self.assertNotEqual(pin_record["hash"], "2468")
        self.assertIn("pbkdf2_sha256", raw)

    def test_lockout_doubles_after_second_block_and_survives_restart(self):
        kiosk_mode.set_exit_credentials(self.root, pin="2468")
        for _ in range(5):
            kiosk_mode.verify_exit(self.root, pin="1357", clock=lambda: 100.0)
        status = kiosk_mode.exit_gate_status(self.root, clock=lambda: 120.0)
        self.assertTrue(status["locked"])
        self.assertEqual(status["retry_after_seconds"], 10.0)
        for _ in range(5):
            kiosk_mode.verify_exit(self.root, pin="1357", clock=lambda: 131.0)
        second = kiosk_mode.exit_gate_status(self.root, clock=lambda: 131.0)
        self.assertEqual(second["retry_after_seconds"], 60.0)

    def test_gesture_exit_and_easy_pin_refusal(self):
        for bad in ("0000", "1234", "4321", "12"):
            with self.subTest(bad=bad):
                with self.assertRaises(KioskError):
                    kiosk_mode.set_exit_credentials(self.root, pin=bad)
        with self.assertRaisesRegex(KioskError, "gesture"):
            kiosk_mode.set_exit_credentials(self.root, gesture="tap,tap,tap,tap")
        kiosk_mode.set_exit_credentials(self.root, gesture=["up", "up", "down", "tap"])
        wrong = kiosk_mode.verify_exit(self.root, gesture="up,down,left,tap", clock=lambda: 10.0)
        self.assertFalse(wrong["ok"])
        right = kiosk_mode.verify_exit(self.root, gesture="up,up,down,tap", clock=lambda: 11.0)
        self.assertTrue(right["ok"])
        self.assertIn("gesture", self.state_file("kiosk.json").read_text(encoding="utf-8").lower())
        self.assertNotIn("up,up,down,tap", self.state_file("kiosk.json").read_text(encoding="utf-8"))

    def test_exit_kiosk_marks_session_closed_only_after_owner_code(self):
        kiosk_mode.setup_phone(self.root)
        kiosk_mode.set_exit_credentials(self.root, pin="2468")
        failed = kiosk_mode.exit_kiosk(self.root, pin="0000", clock=lambda: 5.0)
        self.assertFalse(failed["ok"])
        self.assertFalse(kiosk_mode.phone_status(self.root)["exit_gate"]["locked"])
        success = kiosk_mode.exit_kiosk(self.root, pin="2468", clock=lambda: 6.0)
        self.assertTrue(success["ok"])
        state = json.loads(self.state_file("kiosk.json").read_text(encoding="utf-8"))
        self.assertTrue(state["phone"]["session_exited"])


class GuardrailTests(TempWorkspaceCase):
    def test_charge_limit_guidance_and_thermal_throttle_pause_resume(self):
        warn = kiosk_mode.evaluate_guardrails(self.root, 85, 38, charging=True, clock=lambda: 1.0)
        self.assertEqual(warn["action"], "ok")
        self.assertTrue(warn["charge"]["exceeded"])
        self.assertIn("Stop charging now", warn["charge"]["message"])
        self.assertTrue(any("50-80%" in line for line in warn["guidance"]))

        throttle = kiosk_mode.evaluate_guardrails(self.root, 70, 41, charging=True, clock=lambda: 2.0)
        self.assertEqual(throttle["action"], "throttle")
        self.assertEqual(throttle["level"], "warn")

        pause = kiosk_mode.evaluate_guardrails(self.root, 70, 46, charging=True, clock=lambda: 3.0)
        self.assertEqual(pause["action"], "pause")
        self.assertTrue(pause["paused"])
        self.assertEqual(pause["level"], "stop")

        still = kiosk_mode.evaluate_guardrails(self.root, 70, 42, charging=True, clock=lambda: 4.0)
        self.assertEqual(still["action"], "pause")
        resumed = kiosk_mode.evaluate_guardrails(self.root, 70, 37, charging=True, clock=lambda: 5.0)
        self.assertEqual(resumed["action"], "resume")
        self.assertFalse(resumed["paused"])

        on_battery = kiosk_mode.evaluate_guardrails(self.root, 85, 36, charging=False, clock=lambda: 6.0)
        self.assertFalse(on_battery["charge"]["exceeded"])

    def test_thermal_report_is_bounded_and_has_no_secrets(self):
        for index in range(60):
            kiosk_mode.evaluate_guardrails(
                self.root, 60, 39 + (index % 5), charging=True, clock=lambda i=index: 100.0 + i
            )
        report = kiosk_mode.thermal_report(self.root)
        self.assertLessEqual(report["readings"], kiosk_mode.THERMAL_HISTORY_LIMIT)
        self.assertEqual(report["readings"], 50)
        self.assertIn("Thermal action:", "\n".join(report["report"]))
        raw = self.state_file("thermal.json").read_text(encoding="utf-8")
        self.assertNotIn("pin", raw.lower())

    def test_invalid_guardrail_policy_is_refused(self):
        with self.assertRaisesRegex(KioskError, "throttle temperature"):
            kiosk_mode.guardrail_policy(throttle_temp_c=45, pause_temp_c=45)
        with self.assertRaisesRegex(KioskError, "between 35 and 60"):
            kiosk_mode.guardrail_policy(throttle_temp_c=20)


class GuidedSetupTests(TempWorkspaceCase):
    def test_beginner_walkthrough_is_step_by_step_and_not_toddler_talk(self):
        payload = kiosk_mode.guided_setup(self.root, experience="beginner")
        self.assertFalse(payload["skip_ahead"])
        ids = [step["id"] for step in payload["steps"]]
        self.assertEqual(
            ids,
            ["phone_check", "exit_code", "allowlist", "autostart", "lock_task", "start", "power"],
        )
        for step in payload["steps"]:
            self.assertIn("plain", step)
            self.assertIn("commands", step)
        text = "\n".join(payload["lines"]).lower()
        for phrase in ("Termux", "owner exit PIN", "Meshtastic", "MeshCore", "ATAK", "lock task", "full screen", "50-80%"):
            self.assertIn(phrase.lower(), text)
        self.assertNotIn("good job", text)
        self.assertNotIn("big kid", text)
        self.assertNotIn("yay", text)
        state = json.loads(self.state_file("kiosk.json").read_text(encoding="utf-8"))
        self.assertEqual(state["setup"]["experience"], "beginner")

    def test_experienced_user_can_skip_ahead_with_no_hand_holding(self):
        payload = kiosk_mode.guided_setup(
            self.root,
            experience="experienced",
            start_step="allowlist",
            completed_steps=["phone_check", "exit_code"],
        )
        self.assertTrue(payload["skip_ahead"])
        self.assertEqual(payload["start_step"], "allowlist")
        self.assertEqual(payload["steps"][0]["id"], "allowlist")
        for step in payload["steps"]:
            self.assertIn("detail", step)
            self.assertNotIn("plain", step)
        text = "\n".join(payload["lines"]).lower()
        self.assertIn("experienced", text)
        self.assertNotIn("good job", text)
        self.assertNotIn("super easy", text)
        state = json.loads(self.state_file("kiosk.json").read_text(encoding="utf-8"))
        self.assertEqual(state["setup"]["completed_steps"], ["phone_check", "exit_code"])
        with self.assertRaisesRegex(KioskError, "unknown guided setup step"):
            kiosk_mode.guided_setup(self.root, start_step="not-a-step")

    def test_guide_emits_only_valid_example_pin_command(self):
        payload = kiosk_mode.guided_setup(self.root, experience="beginner")
        commands = "\n".join(payload["commands"])
        self.assertIn("OFFGRID_KIOSK_PIN=2468 sh scripts/termux_kiosk.sh install", commands)
        self.assertNotIn("PIN=1234", commands)
        self.assertIn("confirm-lockdown", commands)
        self.assertNotIn("sh scripts/termux_kiosk.sh install", payload["commands"])
        self.assertNotIn("offgrid kiosk exit-set", commands)
        self.assertEqual(kiosk_mode._validate_pin("2468"), "2468")


class BootTimingRecoveryTests(TempWorkspaceCase):
    def _watchdog(self, clock, start, probe, **kwargs):
        if not (self.root / ".offgrid" / "kiosk" / "home-config.json").exists():
            kiosk_mode.setup_home(self.root)
        return kiosk_mode.HomeWatchdog(
            self.root,
            start=start,
            probe=probe,
            clock=lambda: clock[0],
            boot_id=kwargs.pop("boot_id", "boot-time"),
            target_seconds=kwargs.pop("target_seconds", 90.0),
            **kwargs,
        )

    def test_cold_boot_to_command_center_timing(self):
        clock = [100.0]
        flag = {"alive": True, "healthy": False}
        watchdog = self._watchdog(
            clock,
            lambda: flag.__setitem__("healthy", True),
            lambda: flag["healthy"],
            alive=lambda: flag["alive"],
            uptime_seconds=lambda: 20.0,
        )
        self.assertEqual(watchdog.boot()["service"], "starting")
        flag["healthy"] = False
        clock[0] = 105.0
        watchdog.tick()
        flag["healthy"] = True
        clock[0] = 112.0
        result = watchdog.tick()
        self.assertEqual(result["service"], "running")
        # Service started 20 s after boot, healthy at 32 s after boot.
        self.assertEqual(watchdog.timing["elapsed_seconds"], 32.0)
        self.assertTrue(watchdog.timing["passed"])
        report = kiosk_mode.boot_timing_report(self.root)
        self.assertIn("Cold boot to Command Center: 32 s", report["report"][0])
        self.assertIn("target 90 s", report["report"][0])

    def test_slow_cold_boot_is_reported_honestly(self):
        clock = [100.0]
        flag = {"healthy": False}
        watchdog = self._watchdog(
            clock,
            lambda: flag.__setitem__("alive", True),
            lambda: flag["healthy"],
            alive=lambda: True,
            uptime_seconds=lambda: 20.0,
        )
        watchdog.boot()
        flag["healthy"] = True
        clock[0] = 195.0
        result = watchdog.tick()
        self.assertEqual(result["service"], "running")
        self.assertEqual(result["timing"]["elapsed_seconds"], 115.0)
        self.assertFalse(result["timing"]["passed"])
        report = kiosk_mode.boot_timing_report(self.root)
        self.assertIn("slower than the target", report["report"][0])

    def test_kill_process_recovery_restarts_and_records_plain_status(self):
        clock = [100.0]
        process = {"alive": True, "healthy": True, "starts": 0}

        def start():
            process["starts"] += 1
            process["alive"] = True
            process["healthy"] = True

        watchdog = self._watchdog(
            clock, start, lambda: process["healthy"], alive=lambda: process["alive"]
        )
        watchdog.boot()
        self.assertEqual(process["starts"], 1)
        process["alive"] = False
        clock[0] = 120.0
        result = watchdog.tick()
        self.assertEqual(result["service"], "restarting")
        self.assertEqual(process["starts"], 2)
        self.assertEqual(result["restarts"], 1)
        self.assertEqual(result["last_restart_reason"], "process_exit")
        self.assertIn("restarted", result["plain"])
        clock[0] = 121.0
        running = watchdog.tick()
        self.assertEqual(running["service"], "running")
        status = kiosk_mode.home_status(self.root)
        self.assertEqual(status["service"], "running")
        self.assertEqual(status["restarts"], 1)

    def test_hang_recovery_stops_and_restarts_after_health_timeout(self):
        clock = [10.0]
        process = {"alive": True, "healthy": False, "starts": 0, "stops": 0}

        def start():
            process["starts"] += 1
            process["alive"] = True
            process["healthy"] = False

        def stop():
            process["stops"] += 1
            process["alive"] = False

        watchdog = self._watchdog(
            clock,
            start,
            lambda: process["healthy"],
            alive=lambda: process["alive"],
            stop=stop,
            hang_timeout_seconds=30.0,
        )
        watchdog.boot()
        process["healthy"] = True
        clock[0] = 15.0
        watchdog.tick()
        process["healthy"] = False
        clock[0] = 20.0
        watchdog.tick()
        clock[0] = 45.0
        still_waiting = watchdog.tick()
        self.assertEqual(still_waiting["service"], "running")
        clock[0] = 50.0
        restarted = watchdog.tick()
        self.assertEqual(process["stops"], 1)
        self.assertEqual(process["starts"], 2)
        self.assertEqual(restarted["service"], "restarting")
        self.assertEqual(restarted["last_restart_reason"], "health_check_hang")
        self.assertIn("did not answer", restarted["plain"])

    def test_failed_start_rolls_back_to_last_known_good_and_reports_plain_status(self):
        kiosk_mode.setup_home(self.root)
        flag = {"config": "bad", "starts": 0, "healthy": True}

        def start():
            flag["starts"] += 1
            if flag["config"] != "good":
                raise OSError("bad config")

        def rollback():
            flag["config"] = "good"

        watchdog = kiosk_mode.HomeWatchdog(
            self.root,
            start=start,
            probe=lambda: flag["healthy"],
            alive=lambda: True,
            rollback=rollback,
            boot_id="boot-rb",
        )
        result = watchdog.boot()
        self.assertTrue(result["rolled_back"])
        self.assertEqual(flag["starts"], 2)
        self.assertIn("last-known-good config", result["plain"])
        self.assertEqual(result["service"], "starting")

    def test_service_failure_status_is_plain_language(self):
        kiosk_mode.setup_home(self.root)
        watchdog = kiosk_mode.HomeWatchdog(
            self.root,
            start=lambda: (_ for _ in ()).throw(OSError("port 8098 busy")),
            probe=lambda: False,
            alive=lambda: False,
            boot_id="boot-fail",
        )
        result = watchdog.boot()
        self.assertEqual(result["service"], "failed")
        self.assertIn("did not start", result["plain"])
        self.assertIn("busy", result["plain"])
        status = kiosk_mode.home_status(self.root)
        self.assertIn("not running", status["plain"])
        self.assertIn("Next", status["plain"])

    def test_corrupt_home_config_reports_failed_not_running(self):
        kiosk_mode.setup_home(self.root)
        kiosk_mode._write_runtime(self.root, {"service": "running", "pid": 77})
        (self.root / ".offgrid" / "kiosk" / "home-config.json").write_text("{broken", encoding="utf-8")
        status = kiosk_mode.home_status(self.root)
        self.assertEqual(status["service"], "failed")
        self.assertFalse(status["configured"])
        self.assertIn("cannot start", status["plain"])

    def test_power_loss_recovery_clears_stale_process_and_rolls_back_bad_config(self):
        kiosk_mode.setup_home(self.root, url="http://127.0.0.1:8098/?kiosk=1")
        kiosk_mode._write_runtime(
            self.root,
            {"boot_id": "boot-old", "service": "running", "phase": "running", "pid": 4321},
        )
        (self.root / ".offgrid" / "kiosk" / "home-config.json").write_text("{broken", encoding="utf-8")
        result = kiosk_mode.recover_after_power_loss(self.root, boot_id="boot-new", clock=lambda: 500.0)
        self.assertTrue(result["power_loss"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(result["config"]["url"], "http://127.0.0.1:8098/?kiosk=1")
        self.assertIn("last-known-good", result["plain"])
        runtime = json.loads(self.state_file("runtime.json").read_text(encoding="utf-8"))
        self.assertIsNone(runtime["pid"])
        self.assertTrue(runtime["recovered_from_power_loss"])
        self.assertEqual(runtime["service"], "starting")
        loaded = kiosk_mode.load_home_config(self.root)
        self.assertEqual(loaded["url"], result["config"]["url"])

    def test_normal_boot_and_missing_last_good_are_honest(self):
        with self.assertRaisesRegex(KioskError, "last-known-good"):
            kiosk_mode.recover_after_power_loss(self.root, boot_id="boot-1")
        kiosk_mode.setup_home(self.root)
        normal = kiosk_mode.recover_after_power_loss(self.root, boot_id="boot-fresh")
        self.assertFalse(normal["power_loss"])
        self.assertIn("Normal boot", normal["plain"])
        kiosk_mode._write_runtime(
            self.root,
            {
                "boot_id": "boot-fresh",
                "service": "stopped",
                "phase": "stopped",
                "desired_running": False,
                "pid": None,
            },
        )
        clean = kiosk_mode.recover_after_power_loss(self.root, boot_id="boot-next")
        self.assertFalse(clean["power_loss"])
        self.assertIn("Normal boot", clean["plain"])
        kiosk_mode._write_runtime(self.root, {"boot_id": "boot-fresh", "service": "running", "desired_running": True})
        (self.root / ".offgrid" / "kiosk" / "last-good.json").write_text("{broken", encoding="utf-8")
        (self.root / ".offgrid" / "kiosk" / "home-config.json").write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(KioskError, "last-known-good"):
            kiosk_mode.recover_after_power_loss(self.root, boot_id="boot-again")


class HomeHubServiceTests(TempWorkspaceCase):
    def test_home_setup_and_service_files_for_all_platforms(self):
        status = kiosk_mode.setup_home(self.root, port=8098, display=True)
        self.assertTrue(status["configured"])
        config = status["config"]
        self.assertIn("--no-open", config["command"])
        self.assertEqual(config["host"], "127.0.0.1")

        linux = kiosk_mode.service_files(self.root, platform="linux", home=self.root / "home")
        unit = linux["offgrid-command.service"]
        self.assertIn("Restart=always", unit)
        self.assertIn("RestartSec=3", unit)
        self.assertIn("kiosk", unit)
        self.assertIn("home-run", unit)
        self.assertIn("--display", unit)
        self.assertIn("--no-open", linux["offgrid-command.service"])
        self.assertIn("systemd/user/offgrid-command.service", linux["install-target.txt"].replace("\\", "/"))

        mac = kiosk_mode.service_files(self.root, platform="darwin", home=self.root / "home")
        plist = mac["com.offgrid.command.plist"]
        self.assertIn("<key>RunAtLoad</key>", plist)
        self.assertIn("<key>KeepAlive</key>", plist)
        self.assertIn("home-run", plist)
        self.assertIn("--display", plist)

        windows = kiosk_mode.service_files(self.root, platform="win32", home=self.root / "home")
        cmd = windows["offgrid-command.cmd"]
        self.assertIn("--no-open", cmd)
        self.assertIn("home-run", cmd)
        self.assertIn("--display", cmd)
        self.assertIn("Startup", windows["install-target.txt"])
        self.assertIn("ONSTART", windows["README.txt"])

    def test_home_install_writes_files_and_apply_uses_runner(self):
        kiosk_mode.setup_home(self.root)
        plan = kiosk_mode.home_install_plan(self.root, platform="linux", home=self.root / "home")
        self.assertIn("offgrid-command.service", plan["files"])
        self.assertTrue(plan["notes"])

        calls = []

        class Result:
            returncode = 0

        def runner(argv):
            calls.append(argv)
            return Result()

        home = self.root / "home"
        result = kiosk_mode.install_home_hub(
            self.root, apply=True, platform="linux", home=home, runner=runner
        )
        self.assertTrue(result["applied"])
        target = home / ".config" / "systemd" / "user" / "offgrid-command.service"
        self.assertTrue(target.is_file())
        self.assertIn("Restart=always", target.read_text(encoding="utf-8"))
        self.assertEqual(
            calls,
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", "offgrid-command.service"],
            ],
        )
        self.assertIn("installed and started", result["plain"])

    def test_home_run_reloads_rolled_back_config_and_uses_system_uptime(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        ready = self.root / "home-ready.txt"
        server_script = self.root / "home_command.py"
        server_script.write_text(
            f"import pathlib, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from http.server import BaseHTTPRequestHandler\n"
            "from offgrid.http_servers import OffGridHTTPServer\n"
            "port = int(sys.argv[1]); ready = pathlib.Path(sys.argv[2])\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        body = b'{\"ok\":true}' if self.path.startswith('/health') else b'not found'\n"
            "        self.send_response(200 if self.path.startswith('/health') else 404)\n"
            "        self.send_header('Content-Length', str(len(body)))\n"
            "        self.end_headers(); self.wfile.write(body)\n"
            "    def log_message(self, *args):\n"
            "        return\n"
            "ready.write_text('started', encoding='utf-8')\n"
            "OffGridHTTPServer(('127.0.0.1', port), Handler).serve_forever()\n",
            encoding="utf-8",
        )
        url = f"http://127.0.0.1:{port}/?kiosk=1"
        config = dict(kiosk_mode.setup_home(self.root, url=url, port=port, display=False)["config"])
        config["command"] = [sys.executable, str(server_script), str(port), str(ready)]
        config["watchdog"] = {"probe_interval": 1, "hang_timeout": 5, "restart_delay": 1, "max_restarts": 0}
        kiosk_mode._write_json(self.root, "home-config.json", config)
        kiosk_mode.save_last_good(self.root, config=config)
        bad = dict(config)
        bad["command"] = [sys.executable, "-c", "import sys; sys.exit(1)"]
        kiosk_mode._write_json(self.root, "home-config.json", bad)

        output = io.StringIO()
        with mock.patch.object(kiosk_mode, "system_uptime_seconds", return_value=123.0):
            with redirect_stdout(output):
                code = cli.main(["kiosk", "home-run", "--workspace", str(self.root), "--max-ticks", "3"])
        self.assertEqual(code, 0, output.getvalue())
        self.assertTrue(ready.is_file(), "rolled-back config did not start the working command")
        self.assertIn("rolled back to the last-known-good config", output.getvalue())
        last = kiosk_mode.boot_timing_report(self.root)["last"]
        self.assertIsNotNone(last)
        self.assertGreaterEqual(last["elapsed_seconds"], 123.0)

    def test_rollback_restores_last_known_good_config(self):
        kiosk_mode.setup_home(self.root, url="http://127.0.0.1:8098/?kiosk=1")
        kiosk_mode.setup_home(self.root, url="http://127.0.0.1:8098/bad")
        restored = kiosk_mode.rollback_to_last_good(self.root)
        self.assertTrue(restored["rolled_back"])
        # setup-home saves a new last-good each time; use an explicit snapshot to check rollback.
        kiosk_mode.setup_home(self.root, url="http://127.0.0.1:8098/good")
        kiosk_mode.save_last_good(self.root)
        (self.root / ".offgrid" / "kiosk" / "home-config.json").write_text("{broken", encoding="utf-8")
        fixed = kiosk_mode.rollback_to_last_good(self.root)
        self.assertEqual(fixed["config"]["url"], "http://127.0.0.1:8098/good")


class OfflineOperationTests(TempWorkspaceCase):
    def test_core_has_no_network_imports_and_runs_with_sockets_blocked(self):
        source = (REPO_ROOT / "offgrid" / "kiosk_mode.py").read_text(encoding="utf-8")
        for token in ("urllib.request", "http.client", "import socket", "import requests", "stripe"):
            self.assertNotIn(token, source)
        import socket

        with mock.patch.object(socket, "socket", side_effect=OSError("network blocked")):
            confirmed = kiosk_mode.setup_phone(
                self.root, lock_task=True, home_launcher=True, escape_paths_closed=True
            )
            self.assertEqual(confirmed["escape_paths"], [])
            kiosk_mode.set_exit_credentials(self.root, pin="2468")
            self.assertTrue(kiosk_mode.verify_exit(self.root, pin="2468")["ok"])
            self.assertEqual(kiosk_mode.evaluate_guardrails(self.root, 70, 39)["action"], "ok")
            kiosk_mode.setup_home(self.root)
            self.assertTrue(kiosk_mode.service_files(self.root, platform="linux")["offgrid-command.service"])
            self.assertTrue(kiosk_mode.boot_timing_report(self.root)["report"])

    def test_cli_offline_commands_work_without_network(self):
        argv = ["kiosk", "setup-phone", "--workspace", str(self.root)]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli.main(argv), 0)
        self.assertIn("Phone kiosk mode is on", output.getvalue())
        guide = io.StringIO()
        with redirect_stdout(guide):
            self.assertEqual(cli.main(["kiosk", "guide", "--workspace", str(self.root), "--experience", "experienced"]), 0)
        self.assertIn("experienced", guide.getvalue())
        guard = io.StringIO()
        with redirect_stdout(guard):
            self.assertEqual(
                cli.main(["kiosk", "guard", "--workspace", str(self.root), "--charge", "85", "--temp", "41"]),
                0,
            )
        self.assertIn("Stop charging now", guard.getvalue())


@unittest.skipUnless(os.name == "posix", "Termux helper uses a POSIX shell")
class TermuxKioskScriptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="offgrid-termux-kiosk-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.am_log = self.root / "am.log"
        self._tool("am", "#!/bin/sh\n" f'printf "am %s\\n" "$*" >> "{self.am_log}"\n')
        self.script = REPO_ROOT / "scripts" / "termux_kiosk.sh"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "TERMUX_VERSION": "0.118",
            "PREFIX": "/data/data/com.termux",
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "OFFGRID_KIOSK_WORKSPACE": str(self.workspace),
            "OFFGRID_KIOSK_PIN": "2468",
            "PYTHONPATH": str(REPO_ROOT),
        }

    def _tool(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, *args, env=None):
        return subprocess.run(
            ["sh", str(self.script), *args],
            cwd=REPO_ROOT,
            env=env or self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )

    def test_help_works_without_termux_and_script_parses(self):
        env = dict(self.env)
        env.pop("TERMUX_VERSION", None)
        env["PREFIX"] = "/usr"
        result = self.run_script("--help", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in ("install", "status", "guide", "lock-setup", "uninstall", "Meshtastic", "MeshCore", "ATAK"):
            self.assertIn(word, result.stdout)
        syntax = subprocess.run(
            ["sh", "-n", str(self.script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        refused = self.run_script("status", env=env)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("inside Termux", refused.stderr)

    def test_install_writes_boot_hook_allowlist_and_open_full_screen_url(self):
        result = self.run_script("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        hook = self.home / ".termux" / "boot" / "offgrid-kiosk"
        self.assertTrue(hook.is_file())
        self.assertIn("OFFGRID-KIOSK-HOOK", hook.read_text(encoding="utf-8"))
        self.assertIn("termux_kiosk.sh", hook.read_text(encoding="utf-8"))
        self.assertTrue(hook.stat().st_mode & stat.S_IXUSR)
        allowlist = self.workspace / ".offgrid" / "kiosk" / "allowlist.txt"
        text = allowlist.read_text(encoding="utf-8")
        for name in ("OffGrid Command Center", "Meshtastic", "MeshCore", "ATAK"):
            self.assertIn(name, text)

        status = self.run_script("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("not locked down yet", status.stdout)
        self.assertIn("Android lock task is not enabled", status.stdout)
        confirmed = self.run_script("confirm-lockdown")
        self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
        ready = self.run_script("status")
        self.assertIn("OffGrid opens full screen and starts at boot", ready.stdout)
        self.assertIn("Phone UI escape paths: none recorded", ready.stdout)

        opened = self.run_script("open")
        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertIn("am start -a android.intent.action.VIEW -d http://127.0.0.1:8098/?kiosk=1", self.am_log.read_text(encoding="utf-8"))

    def test_install_requires_exit_code_and_does_not_overwrite_other_hook(self):
        env = dict(self.env)
        env.pop("OFFGRID_KIOSK_PIN", None)
        missing = self.run_script("install", env=env)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("OFFGRID_KIOSK_PIN", missing.stderr)

        boot = self.home / ".termux" / "boot"
        boot.mkdir(parents=True)
        other = boot / "offgrid-kiosk"
        other.write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        self.assertEqual(self.run_script("install").returncode, 2)
        self.assertIn("different boot hook", self.run_script("install").stderr)
        forced = self.run_script("install", "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertTrue((self.workspace / ".offgrid" / "kiosk" / "boot-hook.backup").is_file())
        uninstall = self.run_script("uninstall")
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertIn("echo other", other.read_text(encoding="utf-8"))

    def test_install_rejects_settings_allowlist_escape_path(self):
        for bad in ("Settings", "Google Chrome", "Files by Google", "Phone by Google"):
            with self.subTest(bad=bad):
                result = self.run_script("install", "--allow-extra", bad)
                self.assertEqual(result.returncode, 1)
                self.assertIn("escape path", result.stderr)
                self.assertFalse((self.home / ".termux" / "boot" / "offgrid-kiosk").exists())

    def test_lock_setup_lists_device_owner_and_uninstall_steps(self):
        result = self.run_script("install", "--device-owner-component", "com.example.kiosk/.Admin")
        self.assertEqual(result.returncode, 0, result.stderr)
        lock = self.run_script("lock-setup")
        self.assertEqual(lock.returncode, 0, lock.stderr)
        for text in (
            "device-owner",
            "Meshtastic",
            "MeshCore",
            "ATAK",
            "Lock task mode",
            "dpm set-device-owner com.example.kiosk/.Admin",
            "confirm-lockdown",
        ):
            self.assertIn(text, lock.stdout)
        uninstall = self.run_script("uninstall")
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        hook = self.home / ".termux" / "boot" / "offgrid-kiosk"
        self.assertFalse(hook.exists())
        self.assertIn("Chats, models, keys and backups were kept", uninstall.stdout)
        state = json.loads((self.workspace / ".offgrid" / "kiosk" / "kiosk.json").read_text(encoding="utf-8"))
        self.assertFalse(state["phone"]["enabled"])
        self.assertTrue((self.workspace / ".offgrid" / "kiosk" / "allowlist.txt").is_file())

    def test_lock_setup_without_device_owner_lists_screen_pinning(self):
        result = self.run_script("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        lock = self.run_script("lock-setup")
        self.assertEqual(lock.returncode, 0, lock.stderr)
        self.assertIn("No device-owner component is saved", lock.stdout)
        self.assertIn("screen pinning", lock.stdout)

    def test_exit_pin_lockout_blocks_even_correct_pin_until_backoff(self):
        self.assertEqual(self.run_script("install").returncode, 0)
        wrong_env = dict(self.env)
        wrong_env["OFFGRID_KIOSK_PIN"] = "0000"
        for index in range(5):
            result = self.run_script("exit", env=wrong_env)
            self.assertEqual(result.returncode, 1, result.stderr)
        locked = self.run_script("exit", env=self.env)
        self.assertEqual(locked.returncode, 1)
        self.assertIn("Too many wrong exit attempts", locked.stdout)
        status = self.run_script("status")
        self.assertIn("Exit gate: configured; locked for", status.stdout)

    def test_phone_status_does_not_call_missing_home_hub_a_failure(self):
        self.assertEqual(self.run_script("install").returncode, 0)
        status = self.run_script("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("Phone kiosk mode is on", status.stdout)
        self.assertIn("not locked down yet", status.stdout)
        self.assertIn("Home hub tier is not configured", status.stdout)
        self.assertNotIn("cannot start", status.stdout)

    def _wait_for(self, predicate, timeout=20.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.1)
        return False

    def _health_ok(self, url):
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                return 200 <= int(response.status) < 300
        except Exception:
            return False

    def test_boot_lifecycle_kill_recovery_owner_exit_and_uninstall(self):
        # A real supervisor process, a real loopback health server and fake Android tools.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        ready = self.root / "ready.txt"
        server_script = self.root / "fake_command.py"
        server_script.write_text(
            "import pathlib, sys\n"
            "from http.server import BaseHTTPRequestHandler\n"
            "from offgrid.http_servers import OffGridHTTPServer\n"
            "port = int(sys.argv[1]); ready = pathlib.Path(sys.argv[2])\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        if self.path.startswith('/health'):\n"
            "            body = b'{\"ok\":true}'\n"
            "            self.send_response(200)\n"
            "        else:\n"
            "            body = b'not found'\n"
            "            self.send_response(404)\n"
            "        self.send_header('Content-Length', str(len(body)))\n"
            "        self.end_headers(); self.wfile.write(body)\n"
            "    def log_message(self, *args):\n"
            "        return\n"
            "ready.write_text('started', encoding='utf-8')\n"
            "OffGridHTTPServer(('127.0.0.1', port), Handler).serve_forever()\n",
            encoding="utf-8",
        )
        url = f"http://127.0.0.1:{port}/?kiosk=1"
        health_url = f"http://127.0.0.1:{port}/health"
        start_cmd = "exec %s %s %s %s" % (
            shlex.quote(sys.executable),
            shlex.quote(str(server_script)),
            port,
            shlex.quote(str(ready)),
        )
        boot_env = {
            **self.env,
            "OFFGRID_KIOSK_START_CMD": start_cmd,
            "OFFGRID_KIOSK_START_TIMEOUT": "20",
            "OFFGRID_KIOSK_HANG_TIMEOUT": "10",
            "OFFGRID_HUB_BATTERY_GUARD": "0",
            "OFFGRID_KIOSK_UPTIME_FILE": str(self.root / "uptime.txt"),
        }
        (self.root / "uptime.txt").write_text("42.5\n", encoding="utf-8")
        install = self.run_script("install", "--url", url)
        self.assertEqual(install.returncode, 0, install.stderr)

        log_path = self.root / "boot-life.log"
        log_handle = log_path.open("w", encoding="utf-8")
        self.addCleanup(log_handle.close)
        boot = subprocess.Popen(
            ["sh", str(self.script), "boot"],
            cwd=REPO_ROOT,
            env=boot_env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )

        def cleanup_process():
            if boot.poll() is None:
                boot.terminate()
                try:
                    boot.wait(timeout=5)
                except Exception:
                    boot.kill()

        self.addCleanup(cleanup_process)
        state = self.workspace / ".offgrid" / "kiosk"
        self.assertTrue(
            self._wait_for(lambda: ready.is_file() and self._health_ok(health_url)),
            "boot did not start the Command Center: " + log_path.read_text(encoding="utf-8", errors="replace"),
        )
        self.assertTrue(
            self._wait_for(
                lambda: self.am_log.is_file()
                and url in self.am_log.read_text(encoding="utf-8")
            ),
            "boot did not open the kiosk URL: " + log_path.read_text(encoding="utf-8", errors="replace"),
        )
        self.assertTrue((state / "supervisor.pid").is_file())
        self.assertTrue((state / "kiosk.pid").is_file())
        timing = json.loads((state / "boot-timing.json").read_text(encoding="utf-8"))
        self.assertEqual(timing["samples"][-1]["elapsed_seconds"], 42.0)

        # Kill the Command Center process: the supervisor must start a new one.
        first_child = int((state / "kiosk.pid").read_text(encoding="utf-8").strip())
        first_opens = self.am_log.read_text(encoding="utf-8").count(url)
        os.kill(first_child, signal.SIGKILL)
        self.assertTrue(
            self._wait_for(
                lambda: (state / "kiosk.pid").is_file()
                and (state / "kiosk.pid").read_text(encoding="utf-8").strip().isdigit()
                and int((state / "kiosk.pid").read_text(encoding="utf-8").strip()) != first_child
                and self._health_ok(health_url),
                timeout=25.0,
            ),
            "kill recovery did not restart: " + log_path.read_text(encoding="utf-8", errors="replace"),
        )
        self.assertTrue(
            self._wait_for(
                lambda: self.am_log.read_text(encoding="utf-8").count(url) > first_opens,
                timeout=10.0,
            ),
            "restarted Command Center did not reopen the kiosk page",
        )

        # Owner exit stops the child and the supervisor; it must not restart again.
        exited = self.run_script("exit")
        self.assertEqual(exited.returncode, 0, exited.stderr)
        self.assertTrue(self._wait_for(lambda: boot.poll() is not None, timeout=15.0))
        opens_after_exit = self.am_log.read_text(encoding="utf-8").count(url)
        time.sleep(1.5)
        self.assertEqual(opens_after_exit, self.am_log.read_text(encoding="utf-8").count(url))
        self.assertFalse((state / "supervisor.pid").exists())
        self.assertFalse((state / "kiosk.pid").exists())

        # Uninstall also stops a running supervisor and removes only the OffGrid hook.
        ready.unlink()
        boot2 = subprocess.Popen(
            ["sh", str(self.script), "boot"],
            cwd=REPO_ROOT,
            env=boot_env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
        self.addCleanup(lambda: boot2.poll() is None and boot2.kill())
        self.assertTrue(
            self._wait_for(lambda: ready.is_file() and self._health_ok(health_url)),
            "second boot did not start: " + log_path.read_text(encoding="utf-8", errors="replace"),
        )
        uninstalled = self.run_script("uninstall")
        self.assertEqual(uninstalled.returncode, 0, uninstalled.stderr)
        self.assertTrue(self._wait_for(lambda: boot2.poll() is not None, timeout=15.0))
        self.assertFalse((self.home / ".termux" / "boot" / "offgrid-kiosk").exists())
        self.assertTrue((state / "allowlist.txt").is_file())


class KioskExitEndpointTests(TempWorkspaceCase):
    def test_owner_exit_endpoint_accepts_code_and_marks_exit_requested(self):
        kiosk_mode.setup_phone(self.root)
        kiosk_mode.set_exit_credentials(self.root, pin="2468")
        app = ControlCenterApp(self.root)
        code, payload = app.handle_post("/api/kiosk/exit", {"pin": "2468"})
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(kiosk_mode.exit_requested(self.root))
        state = json.loads(self.state_file("kiosk.json").read_text(encoding="utf-8"))
        self.assertTrue(state["phone"]["session_exited"])

    def test_owner_exit_endpoint_refuses_wrong_code_and_reports_lockout(self):
        kiosk_mode.setup_phone(self.root)
        kiosk_mode.set_exit_credentials(self.root, pin="2468", clock=lambda: 100.0)
        app = ControlCenterApp(self.root, clock=lambda: 100.0)
        for index in range(4):
            code, payload = app.handle_post("/api/kiosk/exit", {"pin": "0000"})
            self.assertEqual(code, 403)
            self.assertFalse(payload["ok"])
            self.assertFalse(payload["locked"])
        code, payload = app.handle_post("/api/kiosk/exit", {"pin": "0000"})
        self.assertEqual(code, 429)
        self.assertTrue(payload["locked"])
        code, payload = app.handle_post("/api/kiosk/exit", {"pin": "2468"})
        self.assertEqual(code, 429)
        self.assertIn("Try again", payload["error"])
        self.assertFalse(kiosk_mode.exit_requested(self.root))

    def test_owner_exit_endpoint_requires_code_and_supports_gesture(self):
        kiosk_mode.setup_phone(self.root)
        kiosk_mode.set_exit_credentials(self.root, gesture="up,up,down,tap")
        app = ControlCenterApp(self.root)
        code, payload = app.handle_post("/api/kiosk/exit", {})
        self.assertEqual(code, 400)
        self.assertFalse(payload["ok"])
        code, payload = app.handle_post("/api/kiosk/exit", {"gesture": "up,up,down,tap"})
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(kiosk_mode.exit_requested(self.root))


class KioskWebAndDocsGateTests(unittest.TestCase):
    def test_command_center_kiosk_fullscreen_asset_is_wired(self):
        control = REPO_ROOT / "offgrid" / "web" / "control"
        index = (control / "index.html").read_text(encoding="utf-8")
        script = (control / "control-kiosk.js").read_text(encoding="utf-8")
        styles = (control / "control.css").read_text(encoding="utf-8")
        self.assertIn('<script src="./control-kiosk.js" defer></script>', index)
        self.assertIn("requestFullscreen", script)
        self.assertIn("wakeLock", script)
        self.assertIn("contextmenu", script)
        self.assertIn("offgrid-kiosk", script)
        self.assertIn("/api/kiosk/exit", script)
        self.assertIn("Owner exit", script)
        self.assertIn("offgrid-kiosk", styles)
        self.assertNotIn("https://", script)
        self.assertNotIn("http://", script)
        node = shutil_which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, "--check", str(control / "control-kiosk.js")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_registration_and_help(self):
        self.assertIn("kiosk", kiosk_cli.HANDLERS)
        self.assertIn("offgrid kiosk", cli.HELP)
        parser = cli.build_parser()
        for argv in (
            ["kiosk", "status"],
            ["kiosk", "setup-phone"],
            ["kiosk", "confirm-lockdown"],
            ["kiosk", "setup-home"],
            ["kiosk", "guide"],
            ["kiosk", "guard", "--charge", "80", "--temp", "40"],
            ["kiosk", "home-install"],
            ["kiosk", "recover"],
            ["kiosk", "rollback"],
            ["kiosk", "uninstall-plan"],
        ):
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, "kiosk")
                self.assertEqual(args.kiosk_command, argv[1])

    def test_docs_readme_changelog_and_packaging_are_updated(self):
        doc = (REPO_ROOT / "docs" / "KIOSK_MODE.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        bundle = (REPO_ROOT / "offgrid" / "_bundle.py").read_text(encoding="utf-8")
        flat = " ".join(doc.split()).lower()
        for phrase in (
            "doogee",
            "termux",
            "does **not** root the phone, wipe the phone, or unlock the bootloader",
            "device-owner lock task",
            "home launcher",
            "meshtastic",
            "meshcore",
            "atak",
            "owner pin or gesture",
            "lockout",
            "reversible uninstall",
            "24/7 charging",
            "40 c",
            "45 c",
            "autostart system service",
            "watchdog",
            "no desktop",
            "plain",
            "last-known-good",
            "guided setup",
            "skip ahead",
            "offline",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(" ".join(phrase.split()).lower(), flat)
        self.assertIn("docs/KIOSK_MODE.md", readme)
        self.assertIn("docs/KIOSK_MODE.md", changelog)
        self.assertIn("docs/KIOSK_MODE.md", pyproject)
        self.assertIn("scripts/termux_kiosk.sh", pyproject)
        self.assertIn("docs/KIOSK_MODE.md", bundle)
        self.assertIn("scripts/termux_kiosk.sh", bundle)
        self.assertIn("Boot-into-OffGrid kiosk mode", changelog)
        self.assertIn("```console\noffgrid kiosk guide", readme)
        self.assertNotIn("```console\\noffgrid kiosk guide", readme)


def shutil_which(name):
    import shutil

    return shutil.which(name)


if __name__ == "__main__":
    unittest.main()
