"""Tests for the live resource guard and guard event log."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from offgrid import resource_guard
from offgrid.embedded_runtime import EmbeddedRuntime
from offgrid.resource_guard import (
    GIB,
    MAX_GUARD_EVENTS,
    GuardError,
    ResourceGuard,
    append_guard_event,
    directory_usage_gb,
    fit_estimate,
    free_disk_gb,
    process_rss_bytes,
    read_guard_events,
)


class FakeProcess:
    def __init__(self, argv=None, **kwargs):
        self.argv = list(argv or [])
        self.kwargs = kwargs
        self.pid = 4242
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 1

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class ResourceGuardEventTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = self.root / ".offgrid" / "command-center" / "guard-events.jsonl"

    def test_event_is_sanitized_redacted_and_private(self):
        event = append_guard_event(
            self.log,
            {
                "at": 10.5,
                "reasons": ["ram_limit", "not-a-reason"],
                "message": "token=SUPERSECRET password: hunter2 stop",
                "metrics": {
                    "process_rss_gb": 2.0,
                    "unexpected": "secret-value",
                },
                "extra_secret": "do-not-save",
            },
        )
        self.assertEqual(event["reasons"], ["ram_limit"])
        raw = self.log.read_text(encoding="utf-8")
        self.assertNotIn("SUPERSECRET", raw)
        self.assertNotIn("hunter2", raw)
        self.assertNotIn("secret-value", raw)
        self.assertNotIn("do-not-save", raw)
        self.assertEqual(event["metrics"]["process_rss_gb"], 2.0)
        if os.name == "posix":
            self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        stored = read_guard_events(self.log)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["message"], event["message"])

    def test_event_log_is_bounded(self):
        for index in range(MAX_GUARD_EVENTS + 25):
            append_guard_event(
                self.log,
                {
                    "at": index,
                    "reasons": ["disk_low"],
                    "message": f"event {index} " + ("x" * 120),
                    "metrics": {"free_disk_gb": 0.01},
                },
            )
        events = read_guard_events(self.log, limit=MAX_GUARD_EVENTS + 50)
        self.assertEqual(len(events), MAX_GUARD_EVENTS)
        self.assertEqual(events[-1]["message"].split()[1], str(MAX_GUARD_EVENTS + 24))
        self.assertLessEqual(self.log.stat().st_size, resource_guard.MAX_GUARD_EVENT_BYTES)

    def test_event_log_refuses_symlink(self):
        if os.name != "posix":
            self.skipTest("symlink permission setup is POSIX only")
        target = self.root / "other.txt"
        target.write_text("keep", encoding="utf-8")
        self.log.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(target, self.log)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        with self.assertRaises(GuardError):
            append_guard_event(self.log, {"reasons": ["ram_limit"]})
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_sample_helpers_return_safe_values(self):
        self.assertIsNone(process_rss_bytes(None))
        self.assertIsNone(process_rss_bytes(-1))
        self.assertIsNone(process_rss_bytes("not-a-pid"))
        free = free_disk_gb(self.root)
        self.assertTrue(free is None or free >= 0)
        (self.root / "file.bin").write_bytes(b"12345")
        usage = directory_usage_gb([self.root])
        self.assertIsNotNone(usage)
        self.assertGreater(usage, 0)
        self.assertIsNone(directory_usage_gb([]))

    def test_fit_estimate_recommends_headroom(self):
        good = fit_estimate(
            model_gb=0.5,
            required_ram_gb=1.0,
            observed_rss_gb=1.0,
            ram_limit_gb=2.0,
        )
        self.assertEqual(good["verdict"], "good")
        self.assertTrue(good["fits_limits"])
        self.assertEqual(good["recommended_ram_gb"], 1.25)

        tight = fit_estimate(
            model_gb=0.5,
            required_ram_gb=1.0,
            observed_rss_gb=1.8,
            ram_limit_gb=2.0,
        )
        self.assertEqual(tight["verdict"], "tight")
        self.assertTrue(tight["fits_limits"])

        over = fit_estimate(
            model_gb=0.5,
            required_ram_gb=1.0,
            observed_rss_gb=2.5,
            ram_limit_gb=2.0,
        )
        self.assertEqual(over["verdict"], "does_not_fit")
        self.assertFalse(over["fits_limits"])

        no_limit = fit_estimate(
            model_gb=0.5, required_ram_gb=1.0, observed_rss_gb=0.8
        )
        self.assertEqual(no_limit["verdict"], "unknown")
        self.assertIsNone(no_limit["ram_limit_gb"])


class ResourceGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = self.root / ".offgrid" / "command-center" / "guard-events.jsonl"

    def make_guard(self, **overrides):
        events = []
        settings = {
            "ram_limit_gb": 1.0,
            "disk_limit_gb": 4.0,
            "pid_getter": lambda: 101,
            "on_breach": events.append,
            "event_log_path": self.log,
            "rss_sampler": lambda pid: 200 * 1024 * 1024,
            "free_disk_sampler": lambda: 10.0,
            "disk_used_sampler": lambda: 1.0,
            "battery_sampler": lambda: 88.0,
            "thermal_sampler": lambda: 41.5,
            "clock": lambda: 1700000000.0,
            "model": "test-model",
            "low_free_disk_gb": 0.1,
        }
        settings.update(overrides)
        return ResourceGuard(**settings), events

    def test_run_once_below_limits_records_no_event(self):
        guard, events = self.make_guard()
        metrics = guard.run_once()
        self.assertEqual(metrics["process_rss_gb"], round(200 / 1024, 4))
        self.assertEqual(metrics["battery_percent"], 88.0)
        self.assertEqual(metrics["thermal_c"], 41.5)
        self.assertEqual(events, [])
        self.assertFalse(self.log.exists())
        status = guard.status()
        self.assertEqual(status["state"], "stopped")
        self.assertIsNone(status["breach"])
        self.assertEqual(status["metrics"]["free_disk_gb"], 10.0)

    def test_ram_limit_stops_once_and_logs(self):
        guard, events = self.make_guard(
            rss_sampler=lambda pid: int(1.5 * GIB),
            clock=lambda: 1234.5,
        )
        guard.run_once()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["reasons"], ["ram_limit"])
        self.assertIn("RAM limit", event["message"])
        self.assertIn("1.5 GB", event["message"])
        self.assertEqual(event["model"], "test-model")
        self.assertEqual(event["at"], 1234.5)
        status = guard.status()
        self.assertEqual(status["state"], "breached")
        self.assertEqual(status["breach"]["reasons"], ["ram_limit"])
        self.assertTrue(status["log_error"] == "")
        guard.run_once()
        self.assertEqual(len(events), 1)
        stored = read_guard_events(self.log)
        self.assertEqual(len(stored), 1)

    def test_disk_limit_and_low_free_disk_breaches(self):
        guard, events = self.make_guard(
            disk_limit_gb=1.0,
            disk_used_sampler=lambda: 1.25,
        )
        guard.run_once()
        self.assertEqual(events[0]["reasons"], ["disk_limit"])
        self.assertIn("disk limit", events[0]["message"])

        other_log = self.root / "low" / "guard-events.jsonl"
        guard2, events2 = self.make_guard(
            event_log_path=other_log,
            free_disk_sampler=lambda: 0.05,
        )
        guard2.run_once()
        self.assertEqual(events2[0]["reasons"], ["disk_low"])
        self.assertIn("safe reserve", events2[0]["message"])

        guard3, events3 = self.make_guard(
            event_log_path=self.root / "both" / "guard-events.jsonl",
            rss_sampler=lambda pid: int(2 * GIB),
            free_disk_sampler=lambda: 0.01,
        )
        guard3.run_once()
        self.assertEqual(events3[0]["reasons"], ["ram_limit", "disk_low"])

    def test_missing_samples_are_not_guessed(self):
        guard, events = self.make_guard(
            rss_sampler=lambda pid: None,
            free_disk_sampler=lambda: None,
            disk_used_sampler=lambda: None,
            battery_sampler=lambda: "bad",
            thermal_sampler=lambda: 9999,
        )
        metrics = guard.run_once()
        self.assertIsNone(metrics["process_rss_gb"])
        self.assertIsNone(metrics["free_disk_gb"])
        self.assertIsNone(metrics["disk_used_gb"])
        self.assertIsNone(metrics["battery_percent"])
        self.assertIsNone(metrics["thermal_c"])
        self.assertEqual(events, [])

    def test_bad_event_log_path_does_not_block_callback(self):
        guard, events = self.make_guard(
            event_log_path=self.root,
            rss_sampler=lambda pid: int(2 * GIB),
        )
        guard.run_once()
        self.assertEqual(len(events), 1)
        status = guard.status()
        self.assertEqual(status["state"], "breached")
        self.assertTrue(status["log_error"])

    def test_thread_watches_and_stops_cleanly(self):
        guard, events = self.make_guard(
            interval=0.02,
            rss_sampler=lambda pid: 200 * 1024 * 1024,
        )
        guard.start()
        self.addCleanup(guard.stop)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if guard.status()["metrics"]:
                break
            time.sleep(0.01)
        self.assertTrue(guard.status()["thread_alive"])
        stopped = guard.stop()
        self.assertEqual(stopped["state"], "stopped")
        self.assertFalse(stopped["thread_alive"])
        self.assertEqual(events, [])

    def test_thread_breach_calls_callback(self):
        guard, events = self.make_guard(
            interval=0.01,
            rss_sampler=lambda pid: int(2 * GIB),
        )
        guard.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not events:
            time.sleep(0.01)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["reasons"], ["ram_limit"])
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and guard.status()["thread_alive"]:
            time.sleep(0.01)
        self.assertFalse(guard.status()["thread_alive"])
        self.assertEqual(guard.status()["state"], "breached")


class EmbeddedRuntimeGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.app = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.app.mkdir()
        binary = self.app / "runtime" / "llama" / "llama-server"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"fake runtime")
        self.model = self.app / "models" / "custom.gguf"
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b"custom model file")
        self.profile = {
            "completed": True,
            "limits": {
                "ram_limit_gb": 1.0,
                "disk_limit_gb": 8.0,
                "cpu_threads": 1,
                "vram_limit_gb": 0.0,
                "model_gb_max": 3.0,
                "allow_gpu": False,
                "on_demand_model": True,
            },
        }

    def test_running_model_is_stopped_and_logged_when_ram_limit_is_crossed(self):
        processes = []

        def factory(argv, **kwargs):
            process = FakeProcess(argv, **kwargs)
            processes.append(process)
            return process

        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile,
            app_root=self.app,
            process_factory=factory,
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18150,
            rss_sampler=lambda pid: int(2 * GIB),
            guard_interval=0.01,
            guard_clock=lambda: 4321.0,
        )
        self.addCleanup(runtime.stop)
        status = runtime.start(wait_seconds=1)
        self.assertEqual(status["state"], "running")
        self.assertIn(status["guard"]["state"], ("watching", "breached"))

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            current = runtime.status()
            if current["guard"]["state"] == "breached" and current["state"] == "error":
                break
            time.sleep(0.01)
        current = runtime.status()
        self.assertEqual(current["guard"]["state"], "breached")
        self.assertEqual(current["state"], "error")
        self.assertIn("safety guard", current["message"])
        self.assertEqual(current["endpoint"], "")
        self.assertEqual(len(processes), 1)
        self.assertTrue(processes[0].terminated)
        self.assertFalse(current["guard"]["thread_alive"])
        self.assertEqual(current["guard"]["breach"]["reasons"], ["ram_limit"])
        events = read_guard_events(self.root / ".offgrid" / "command-center" / "guard-events.jsonl")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["reasons"], ["ram_limit"])
        stopped = runtime.stop()
        self.assertEqual(stopped["state"], "stopped")

    def test_status_stays_read_only_and_guard_can_be_disabled(self):
        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile,
            app_root=self.app,
            guard_enabled=False,
        )
        status = runtime.status()
        self.assertFalse(status["guard"]["enabled"])
        self.assertEqual(status["guard"]["state"], "off")
        self.assertFalse((self.root / ".offgrid").exists())

        processes = []
        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile,
            app_root=self.app,
            guard_enabled=False,
            process_factory=lambda argv, **kw: processes.append(FakeProcess(argv, **kw))
            or processes[-1],
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18151,
        )
        self.addCleanup(runtime.stop)
        started = runtime.start(wait_seconds=1)
        self.assertEqual(started["state"], "running")
        self.assertFalse(started["guard"]["enabled"])
        self.assertEqual(started["guard"]["state"], "off")

    def test_guard_start_failure_does_not_leave_child(self):
        processes = []
        runtime = EmbeddedRuntime(
            self.root,
            profile=self.profile,
            app_root=self.app,
            process_factory=lambda argv, **kw: processes.append(FakeProcess(argv, **kw))
            or processes[-1],
            probe=lambda endpoint: True,
            port_finder=lambda ports: 18152,
            guard_clock=lambda: 1.0,
        )
        self.addCleanup(runtime.stop)
        original = EmbeddedRuntime._build_guard_locked

        def broken(self, key):
            raise RuntimeError("guard could not start")

        EmbeddedRuntime._build_guard_locked = broken
        try:
            with self.assertRaises(Exception) as caught:
                runtime.start(wait_seconds=1)
            self.assertIn("guard", str(caught.exception).lower())
        finally:
            EmbeddedRuntime._build_guard_locked = original
        self.assertTrue(processes)
        self.assertTrue(processes[0].terminated)
        self.assertEqual(runtime._child, None)


if __name__ == "__main__":
    unittest.main()
