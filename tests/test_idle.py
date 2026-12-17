"""The read-only idle gate for automatic maintenance stays local and honest."""

from __future__ import annotations

import math
import os
import re
import tempfile
import types
import unittest
from pathlib import Path

from offgrid.idle import (
    DEFAULT_QUIET_MINUTES,
    IDLE_NOTE,
    INTERNAL_LOG_NAMES,
    IdleGate,
    maintenance_idle_gate,
)

NOW = 1_700_000_000.0
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SNAPSHOT_KEYS = {
    "idle",
    "quiet_minutes",
    "quiet_seconds",
    "last_activity",
    "last_activity_iso",
    "last_activity_file",
    "quiet_for",
    "load_1m",
    "load_limit",
    "load_ok",
    "load_available",
    "reason",
    "note",
}


class IdleGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / ".offgrid"

    def gate(self, **kwargs):
        options = {
            "clock": lambda: NOW,
            "load_average": lambda: 0.1,
            "cpu_count": 2,
        }
        options.update(kwargs)
        return IdleGate(self.root, **options)

    def write_log(self, name, mtime, text="{}\n"):
        self.state.mkdir(parents=True, exist_ok=True)
        path = self.state / name
        path.write_text(text, encoding="utf-8")
        os.utime(str(path), (mtime, mtime))
        return path

    # -- idle and busy -----------------------------------------------------
    def test_no_state_dir_or_logs_is_idle_and_creates_nothing(self):
        gate = self.gate()
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertEqual(snap["last_activity"], 0.0)
        self.assertEqual(snap["last_activity_iso"], "")
        self.assertEqual(snap["last_activity_file"], "")
        self.assertIsNone(snap["quiet_for"])
        self.assertEqual(snap["load_1m"], 0.1)
        self.assertTrue(snap["load_ok"])
        self.assertTrue(snap["load_available"])
        self.assertIn("no recent user activity", snap["reason"])
        self.assertEqual(snap["note"], IDLE_NOTE)
        self.assertEqual(gate.wait_seconds(), 0.0)
        self.assertTrue(gate.is_idle())
        self.assertFalse(self.state.exists())

    def test_no_logs_but_state_dir_exists_is_idle(self):
        self.state.mkdir(parents=True)
        snap = self.gate().snapshot()
        self.assertTrue(snap["idle"])
        self.assertIsNone(snap["quiet_for"])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_recent_session_log_is_busy_until_quiet_period(self):
        self.write_log("20260101-120000.jsonl", NOW - 120.0)
        gate = self.gate(quiet_minutes=15.0)
        snap = gate.snapshot()
        self.assertFalse(snap["idle"])
        self.assertEqual(snap["last_activity"], NOW - 120.0)
        self.assertEqual(snap["last_activity_file"], "20260101-120000.jsonl")
        self.assertRegex(snap["last_activity_iso"], ISO_RE)
        self.assertEqual(snap["quiet_for"], 120.0)
        self.assertEqual(snap["quiet_minutes"], 15.0)
        self.assertEqual(snap["quiet_seconds"], 900.0)
        self.assertIn("user activity 2 min ago", snap["reason"])
        self.assertEqual(gate.wait_seconds(), 780.0)
        self.assertLessEqual(gate.wait_seconds(), snap["quiet_seconds"])
        self.assertFalse(gate.is_idle())

    def test_quiet_period_boundary_and_future_mtime(self):
        path = self.write_log("20260101-120000.jsonl", NOW - 900.0)
        gate = self.gate(quiet_minutes=15.0)
        self.assertTrue(gate.is_idle())
        self.assertEqual(gate.wait_seconds(), 0.0)

        path_future = self.write_log("20260101-120001.jsonl", NOW + 30.0)
        self.addCleanup(lambda: path_future.unlink() if path_future.exists() else None)
        snap = gate.snapshot()
        self.assertFalse(snap["idle"])
        self.assertEqual(snap["quiet_for"], 0.0)
        self.assertEqual(gate.wait_seconds(), 900.0)
        self.assertTrue(path.exists())

    def test_stale_log_is_idle_with_low_load_reason(self):
        self.write_log("20260101-120000.jsonl", NOW - 3600.0)
        gate = self.gate(quiet_minutes=15.0)
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertEqual(snap["quiet_for"], 3600.0)
        self.assertTrue(snap["load_ok"])
        self.assertEqual(
            snap["reason"], "no recent user activity and load is low"
        )
        self.assertEqual(gate.wait_seconds(), 0.0)

    def test_newest_of_several_logs_wins(self):
        self.write_log("20260101-090000.jsonl", NOW - 7200.0)
        self.write_log("20260101-120000.jsonl", NOW - 45.0)
        self.write_log("20260101-100000.jsonl", NOW - 3600.0)
        snap = self.gate().snapshot()
        self.assertFalse(snap["idle"])
        self.assertEqual(snap["last_activity_file"], "20260101-120000.jsonl")
        self.assertEqual(snap["quiet_for"], 45.0)
        self.assertIn("45 sec ago", snap["reason"])

    # -- internal logs -----------------------------------------------------
    def test_internal_and_non_session_logs_are_ignored(self):
        stale = self.write_log("20260101-090000.jsonl", NOW - 7200.0)
        for name in (
            "sync.jsonl",
            "security.jsonl",
            "events.jsonl",
            "maintenance.jsonl",
            "pairing.jsonl",
            "camera.jsonl",
            "notices.jsonl",
            "custom.jsonl",
            "maintenance-state.json",
            "notices.json",
            "state.json",
            "ledger.db",
        ):
            self.write_log(name, NOW - 5.0)
        self.write_log("20260101-120000-sync.jsonl", NOW - 5.0)
        gate = self.gate()
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertEqual(snap["last_activity"], stale.stat().st_mtime)
        self.assertEqual(snap["last_activity_file"], "20260101-090000.jsonl")

    def test_internal_names_are_lowercase_frozen_set(self):
        self.assertTrue(all(name == name.lower() for name in INTERNAL_LOG_NAMES))
        self.assertIn("sync.jsonl", INTERNAL_LOG_NAMES)

    # -- CPU load ----------------------------------------------------------
    def test_high_cpu_load_blocks_and_wait_is_zero(self):
        self.write_log("20260101-090000.jsonl", NOW - 7200.0)
        gate = self.gate(load_average=lambda: 5.0, cpu_count=2)
        self.assertEqual(gate.load_limit, 1.6)
        snap = gate.snapshot()
        self.assertFalse(snap["idle"])
        self.assertFalse(snap["load_ok"])
        self.assertTrue(snap["load_available"])
        self.assertEqual(snap["load_1m"], 5.0)
        self.assertEqual(
            snap["reason"], "CPU load 5 is above limit 1.6"
        )
        self.assertEqual(gate.wait_seconds(), 0.0)
        self.assertEqual(gate.describe(), "free-time check: busy - " + snap["reason"])

    def test_load_at_or_below_limit_is_idle(self):
        gate = self.gate(load_average=lambda: 1.6, cpu_count=2)
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertTrue(snap["load_ok"])

    def test_unknown_load_never_blocks(self):
        self.write_log("20260101-090000.jsonl", NOW - 7200.0)
        gate = self.gate(load_average=lambda: None)
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertIsNone(snap["load_1m"])
        self.assertFalse(snap["load_available"])
        self.assertTrue(snap["load_ok"])
        self.assertEqual(
            snap["reason"], "no recent user activity; CPU load is not available"
        )

        def broken():
            raise OSError("no load average here")

        gate_broken = self.gate(load_average=broken)
        snap_broken = gate_broken.snapshot()
        self.assertTrue(snap_broken["idle"])
        self.assertIsNone(snap_broken["load_1m"])
        self.assertFalse(snap_broken["load_available"])
        self.assertTrue(snap_broken["load_ok"])

    def test_recent_activity_is_busy_even_when_load_is_unknown(self):
        self.write_log("20260101-120000.jsonl", NOW - 30.0)
        snap = self.gate(load_average=lambda: None).snapshot()
        self.assertFalse(snap["idle"])
        self.assertTrue(snap["load_ok"])
        self.assertIn("user activity", snap["reason"])

    def test_activity_and_high_load_together_wait_for_quiet_period(self):
        self.write_log("20260101-120000.jsonl", NOW - 60.0)
        gate = self.gate(load_average=lambda: 9.0, cpu_count=2)
        snap = gate.snapshot()
        self.assertFalse(snap["idle"])
        self.assertFalse(snap["load_ok"])
        self.assertIn("user activity", snap["reason"])
        self.assertEqual(gate.wait_seconds(), 840.0)

    def test_load_limit_floor_and_scaling(self):
        self.assertEqual(self.gate(cpu_count=0).load_limit, 0.8)
        self.assertEqual(self.gate(cpu_count=1).load_limit, 0.8)
        self.assertEqual(self.gate(cpu_count=2).load_limit, 1.6)
        self.assertEqual(self.gate(cpu_count=8).load_limit, 6.4)
        self.assertEqual(self.gate(cpu_count="bad").load_limit, 0.8)
        self.assertEqual(self.gate(cpu_count=True).load_limit, 0.8)

    def test_default_load_reader_is_safe_to_call(self):
        gate = IdleGate(self.root)
        value = gate.load_1m()
        self.assertTrue(value is None or (isinstance(value, float) and value >= 0))

    # -- confinement -------------------------------------------------------
    def test_symlinked_log_is_ignored_and_outside_file_not_read(self):
        outside = self.root / "outside-session.jsonl"
        outside.write_text("outside\n", encoding="utf-8")
        os.utime(str(outside), (NOW - 5.0, NOW - 5.0))
        self.state.mkdir(parents=True)
        link = self.state / "20260101-120000.jsonl"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        gate = self.gate()
        self.assertIsNone(gate.last_activity())
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertEqual(snap["last_activity_file"], "")
        self.assertEqual(snap["last_activity"], 0.0)

    def test_symlinked_state_dir_is_ignored(self):
        real_state = self.root / "real-state"
        real_state.mkdir()
        recent = real_state / "20260101-120000.jsonl"
        recent.write_text("{}\n", encoding="utf-8")
        os.utime(str(recent), (NOW - 5.0, NOW - 5.0))
        try:
            self.state.symlink_to(real_state, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        gate = self.gate()
        self.assertIsNone(gate.last_activity())
        self.assertTrue(gate.snapshot()["idle"])

    def test_activity_paths_override_is_confined_and_skips_internal_logs(self):
        custom = self.write_log("custom.jsonl", NOW - 45.0)
        internal = self.write_log("sync.jsonl", NOW - 5.0)
        outside = self.root / "outside.jsonl"
        outside.write_text("{}\n", encoding="utf-8")
        os.utime(str(outside), (NOW - 5.0, NOW - 5.0))

        self.assertTrue(self.gate().is_idle())
        snap = self.gate(activity_paths=["custom.jsonl"]).snapshot()
        self.assertFalse(snap["idle"])
        self.assertEqual(snap["last_activity_file"], "custom.jsonl")
        self.assertEqual(snap["quiet_for"], 45.0)
        self.assertEqual(custom.stat().st_mtime, NOW - 45.0)

        self.assertTrue(self.gate(activity_paths=["sync.jsonl"]).is_idle())
        self.assertTrue(self.gate(activity_paths=["../outside.jsonl"]).is_idle())
        self.assertTrue(self.gate(activity_paths=[outside]).is_idle())
        self.assertTrue(self.gate(activity_paths=[internal.name]).is_idle())
        absolute_inside = self.gate(activity_paths=[str(custom)])
        self.assertFalse(absolute_inside.is_idle())

    def test_non_timestamp_jsonl_is_not_user_activity_by_default(self):
        self.write_log("notes.jsonl", NOW - 5.0)
        self.assertTrue(self.gate().is_idle())

    # -- options and config ------------------------------------------------
    def test_explicit_invalid_quiet_minutes_raises_but_bad_config_falls_back(self):
        for bad in (0, -1, -0.5, float("nan"), float("inf"), "nope", True):
            with self.assertRaises(ValueError):
                IdleGate(self.root, quiet_minutes=bad)
        self.assertEqual(self.gate(quiet_minutes=0.5).quiet_minutes, 0.5)

        for bad in (0, -5, float("nan"), float("inf"), "bad", None, True):
            config = types.SimpleNamespace(
                session_dir=".offgrid", self_improve_idle_minutes=bad
            )
            gate = IdleGate(self.root, config)
            self.assertEqual(gate.quiet_minutes, DEFAULT_QUIET_MINUTES)
            self.assertEqual(gate.quiet_seconds, DEFAULT_QUIET_MINUTES * 60.0)

        config = types.SimpleNamespace(
            session_dir=".offgrid", self_improve_idle_minutes=7.5
        )
        self.assertEqual(IdleGate(self.root, config).quiet_minutes, 7.5)

    def test_workspace_object_config_and_convenience_constructor(self):
        state = self.root / "state"
        state.mkdir()
        log = state / "20260101-120000.jsonl"
        log.write_text("{}\n", encoding="utf-8")
        os.utime(str(log), (NOW - 60.0, NOW - 60.0))
        config = types.SimpleNamespace(
            session_dir="state", self_improve_idle_minutes=10.0
        )
        workspace = types.SimpleNamespace(root=self.root)
        gate = IdleGate(
            workspace,
            config,
            clock=lambda: NOW,
            load_average=lambda: 0.0,
        )
        self.assertEqual(gate.state_dir, state)
        snap = gate.snapshot()
        self.assertFalse(snap["idle"])
        self.assertEqual(snap["quiet_seconds"], 600.0)
        self.assertEqual(snap["quiet_for"], 60.0)
        self.assertEqual(gate.wait_seconds(), 540.0)
        self.assertEqual(snap["last_activity_file"], "20260101-120000.jsonl")

        convenience = maintenance_idle_gate(workspace, config)
        self.assertIsInstance(convenience, IdleGate)
        self.assertEqual(convenience.quiet_minutes, 10.0)
        self.assertEqual(convenience.state_dir, state)

    def test_default_config_and_weights(self):
        gate = IdleGate(self.root, clock=lambda: NOW, load_average=lambda: 0.0)
        self.assertEqual(gate.state_dir, self.root / ".offgrid")
        self.assertEqual(gate.quiet_minutes, DEFAULT_QUIET_MINUTES)
        self.assertEqual(gate.cpu_count, max(1, os.cpu_count() or 1))

    # -- snapshot shape, describe, read-only ------------------------------
    def test_snapshot_keys_types_and_iso_format(self):
        self.write_log("20260101-120000.jsonl", NOW - 90.0)
        snap = self.gate().snapshot()
        self.assertEqual(set(snap), SNAPSHOT_KEYS)
        self.assertIsInstance(snap["idle"], bool)
        self.assertIsInstance(snap["quiet_minutes"], float)
        self.assertIsInstance(snap["quiet_seconds"], float)
        self.assertIsInstance(snap["last_activity"], float)
        self.assertIsInstance(snap["last_activity_iso"], str)
        self.assertRegex(snap["last_activity_iso"], ISO_RE)
        self.assertEqual(snap["last_activity_iso"], "2023-11-14T22:11:50Z")
        self.assertIsInstance(snap["last_activity_file"], str)
        self.assertIsInstance(snap["quiet_for"], float)
        self.assertIsInstance(snap["load_1m"], float)
        self.assertIsInstance(snap["load_limit"], float)
        self.assertIsInstance(snap["load_ok"], bool)
        self.assertIsInstance(snap["load_available"], bool)
        self.assertIsInstance(snap["reason"], str)
        self.assertEqual(snap["note"], IDLE_NOTE)
        self.assertEqual(snap["quiet_for"], 90.0)

        line = self.gate().describe()
        self.assertNotIn("\n", line)
        self.assertTrue(line.startswith("free-time check: busy - "))
        self.assertIn(snap["reason"], line)

        idle_line = self.gate(load_average=lambda: 0.0).describe(now=NOW + 3600.0)
        self.assertTrue(idle_line.startswith("free-time check: idle - "))

    def test_calls_are_strictly_read_only(self):
        log = self.write_log("20260101-120000.jsonl", NOW - 3600.0, "{}\n")
        before_files = sorted(p.name for p in self.state.iterdir())
        before_stat = log.stat()
        before_bytes = log.read_bytes()
        gate = self.gate()
        for _ in range(2):
            gate.snapshot()
            gate.is_idle()
            gate.wait_seconds()
            gate.describe()
            gate.last_activity()
            gate.load_1m()
        after_files = sorted(p.name for p in self.state.iterdir())
        after_stat = log.stat()
        self.assertEqual(before_files, after_files)
        self.assertEqual(before_bytes, log.read_bytes())
        self.assertEqual(before_stat.st_size, after_stat.st_size)
        self.assertEqual(before_stat.st_mtime, after_stat.st_mtime)

    def test_expired_quiet_period_describes_idle_and_unavailable_load(self):
        self.write_log("20260101-120000.jsonl", NOW - 3600.0)
        gate = self.gate(load_average=lambda: None, quiet_minutes=1.0)
        snap = gate.snapshot()
        self.assertTrue(snap["idle"])
        self.assertIn("CPU load is not available", snap["reason"])
        self.assertEqual(gate.wait_seconds(), 0.0)

    def test_nan_and_infinite_clock_values_are_ignored(self):
        self.write_log("20260101-120000.jsonl", NOW - 60.0)
        gate = self.gate(clock=lambda: float("nan"))
        # A broken clock value falls back to a real timestamp, but the fixed
        # file mtime is far in the past either way, so it must be idle.
        snap = gate.snapshot(now=float("inf"))
        self.assertTrue(snap["idle"])
        self.assertEqual(gate.snapshot(now=NOW)["quiet_for"], 60.0)
        self.assertFalse(math.isnan(gate.snapshot(now=float("nan"))["quiet_for"]))


if __name__ == "__main__":
    unittest.main()
