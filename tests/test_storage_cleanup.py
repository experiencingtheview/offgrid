"""Dry-run cleanup of abandoned install transaction and archive temporaries."""

import io
import json
import os
import platform
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import install_transaction
from offgrid.cli import main


def set_age(path: Path, days: float, now: float) -> None:
    stamp = now - days * 86400.0
    try:
        os.utime(path, (stamp, stamp), follow_symlinks=False)
    except NotImplementedError:
        os.utime(path, (stamp, stamp))


def snapshot(root: Path):
    result = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        info = path.lstat()
        if path.is_symlink():
            result[relative] = ("link", os.readlink(path))
        elif path.is_file():
            result[relative] = (
                "file",
                info.st_mode,
                info.st_mtime_ns,
                path.read_bytes(),
            )
        else:
            result[relative] = ("dir", info.st_mode, info.st_mtime_ns)
    return result


class StorageCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.device = self.root / "device"
        self.device.mkdir()
        self.destination = self.device / "offgrid"
        self.destination.mkdir()
        self.paths = install_transaction.transaction_paths(self.destination)
        self.paths.root.mkdir(parents=True)
        self.key = self.paths.key
        self.now = time.time()

    def tearDown(self):
        self.temp.cleanup()

    def make_tree(self, name: str, size: int = 8) -> Path:
        path = self.paths.root / name
        path.mkdir(parents=True)
        (path / "payload").write_bytes(b"x" * size)
        return path

    def test_dry_run_keeps_active_state_and_latest_diagnostic_quarantine(self):
        old_tree = self.make_tree(f"{self.key}.quarantine-old", 11)
        old_state = self.make_tree(f"{self.key}.quarantine-state-old", 3)
        latest_tree = self.make_tree(f"{self.key}.quarantine-latest", 13)
        latest_state = self.make_tree(
            f"{self.key}.quarantine-state-latest", 5
        )
        state_tree = self.make_tree(f"{self.key}.quarantine-from-state", 6)
        state_state = self.make_tree(
            f"{self.key}.quarantine-state-from-state", 4
        )
        active_stage = self.make_tree(f"{self.key}.stage-active", 7)
        old_stage = self.make_tree(f"{self.key}.stage-old", 17)
        old_previous = self.make_tree(f"{self.key}.previous-old", 19)
        previous_state = self.make_tree(f"{self.key}.previous-state", 23)
        journal_temp = (
            self.paths.root
            / f".{self.key}.journal.json.1234.abcd.tmp"
        )
        journal_temp.write_bytes(b"journal temp")
        self.paths.state_dir.mkdir(parents=True)
        state_temp = (
            self.paths.state_dir
            / ".install-state.json.1234.abcd.tmp"
        )
        state_temp.write_bytes(b"state temp")
        archive_temp = self.device / (
            f".{install_transaction.recovery_archive_path(self.destination, 1).name}"
            ".abcdefgh"
        )
        archive_temp.mkdir()
        (archive_temp / "payload").write_bytes(b"archive temp")
        archive_backup = self.device / (
            f".{self.key}.recovery.old-0123456789abcdef0123456789abcdef"
        )
        archive_backup.mkdir()
        (archive_backup / "payload").write_bytes(b"archive backup")

        for path in (
            old_tree,
            old_state,
            state_tree,
            state_state,
            active_stage,
            old_stage,
            old_previous,
            previous_state,
            journal_temp,
            state_temp,
            archive_temp,
            archive_backup,
        ):
            set_age(path, 5, self.now)
        set_age(latest_tree, 2, self.now)
        set_age(latest_state, 2, self.now)

        (self.paths.root / f"{self.key}.journal.json").write_text(
            json.dumps(
                {
                    "schema": install_transaction.JOURNAL_SCHEMA,
                    "staging": str(active_stage),
                    "quarantine": str(latest_tree),
                    "quarantine_state_dir": str(latest_state),
                }
            ),
            encoding="utf-8",
        )
        (self.destination / install_transaction.STATE_NAME).write_text(
            json.dumps(
                {
                    "quarantine": str(state_tree),
                    "quarantine_state_dir": str(state_state),
                }
            ),
            encoding="utf-8",
        )

        before = snapshot(self.root)
        report = install_transaction.storage_cleanup(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024 * 1024,
            now=self.now,
        )
        after = snapshot(self.root)

        self.assertTrue(report.dry_run)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(before, after)
        candidate_paths = {item.path for item in report.candidates}
        preserved_paths = {item.path for item in report.preserved}
        self.assertIn(old_tree, candidate_paths)
        self.assertIn(old_state, candidate_paths)
        self.assertIn(old_stage, candidate_paths)
        self.assertIn(old_previous, candidate_paths)
        self.assertIn(previous_state, candidate_paths)
        self.assertIn(journal_temp, candidate_paths)
        self.assertIn(state_temp, candidate_paths)
        self.assertIn(archive_temp, candidate_paths)
        self.assertIn(archive_backup, candidate_paths)
        self.assertNotIn(active_stage, candidate_paths)
        self.assertIn(active_stage, preserved_paths)
        self.assertNotIn(latest_tree, candidate_paths)
        self.assertNotIn(latest_state, candidate_paths)
        self.assertIn(latest_tree, preserved_paths)
        self.assertIn(latest_state, preserved_paths)
        self.assertNotIn(state_tree, candidate_paths)
        self.assertNotIn(state_state, candidate_paths)
        self.assertIn(state_tree, preserved_paths)
        self.assertIn(state_state, preserved_paths)
        self.assertIn(
            "latest diagnostic quarantine",
            next(
                item.reason
                for item in report.preserved
                if item.path == latest_tree
            ),
        )
        self.assertGreater(report.reclaimable_bytes, 0)

    def test_newest_quarantine_pair_is_preserved_without_active_state(self):
        old_tree = self.make_tree(f"{self.key}.quarantine-old", 10)
        old_state = self.make_tree(f"{self.key}.quarantine-state-old", 2)
        new_tree = self.make_tree(f"{self.key}.quarantine-new", 10)
        new_state = self.make_tree(f"{self.key}.quarantine-state-new", 2)
        set_age(old_tree, 5, self.now)
        set_age(old_state, 5, self.now)
        set_age(new_tree, 2, self.now)
        set_age(new_state, 2, self.now)

        report = install_transaction.storage_cleanup(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )

        self.assertEqual(
            {item.path for item in report.candidates},
            {old_tree, old_state},
        )
        preserved = {item.path for item in report.preserved}
        self.assertIn(new_tree, preserved)
        self.assertIn(new_state, preserved)

    def test_age_limit_keeps_young_temporaries(self):
        young = self.make_tree(f"{self.key}.stage-young", 4)
        old = self.make_tree(f"{self.key}.stage-old", 4)
        set_age(young, 0.25, self.now)
        set_age(old, 3, self.now)

        report = install_transaction.storage_cleanup(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )

        self.assertEqual([item.path for item in report.candidates], [old])
        self.assertIn(young, {item.path for item in report.preserved})
        self.assertIn(
            "age limit",
            next(
                item.reason
                for item in report.preserved
                if item.path == young
            ),
        )

    def test_size_limit_caps_the_reclaimable_plan(self):
        newest = self.make_tree(f"{self.key}.stage-newest", 100)
        middle = self.make_tree(f"{self.key}.stage-middle", 100)
        oldest = self.make_tree(f"{self.key}.stage-oldest", 100)
        set_age(newest, 3, self.now)
        set_age(middle, 4, self.now)
        set_age(oldest, 5, self.now)

        report = install_transaction.storage_cleanup(
            self.destination,
            max_age_days=1,
            max_size_bytes=150,
            now=self.now,
        )

        self.assertEqual([item.path for item in report.candidates], [oldest])
        self.assertLessEqual(report.reclaimable_bytes, 150)
        self.assertIn(middle, {item.path for item in report.preserved})
        self.assertIn(newest, {item.path for item in report.preserved})
        self.assertIn(
            "size limit",
            next(
                item.reason
                for item in report.preserved
                if item.path == middle
            ),
        )

    def test_stage_lease_protects_an_active_build_and_discard_cleans_it(self):
        staged = install_transaction.prepare_directory_stage(self.destination)
        before = snapshot(self.root)

        report = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=0.0001,
            max_size_bytes=1024,
        )

        self.assertEqual(report.removed, ())
        self.assertTrue(staged.stage.is_dir())
        self.assertTrue(staged.lease.is_file())
        self.assertEqual(snapshot(self.root), before)
        self.assertIn(
            "active build lease",
            {item.reason for item in report.preserved},
        )

        # The older dry-run storage planner must not offer a live stage for
        # deletion either.
        set_age(staged.stage, 5, self.now)
        dry_run = install_transaction.storage_cleanup(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )
        self.assertNotIn(staged.stage, {item.path for item in dry_run.candidates})
        self.assertIn(staged.stage, {item.path for item in dry_run.preserved})

        install_transaction.discard_directory_stage(staged)
        self.assertFalse(staged.stage.exists())
        self.assertFalse(staged.lease.exists())

    def test_abandoned_stage_is_reclaimed_immediately(self):
        staged = install_transaction.prepare_directory_stage(self.destination)
        (staged.stage / "model.gguf").write_bytes(b"x" * 4096)
        install_transaction.abandon_directory_stage(staged)
        before_destination = snapshot(self.destination)

        report = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=30,
            max_size_bytes=1024 * 1024,
        )

        self.assertEqual(report.removed, (staged.stage,))
        self.assertEqual(report.reclaimed_bytes, 4096)
        self.assertFalse(staged.stage.exists())
        self.assertFalse(staged.lease.exists())
        self.assertFalse((self.destination / "model.gguf").exists())
        self.assertEqual(snapshot(self.destination), before_destination)

    def test_cleanup_reclaims_a_stage_whose_owner_died(self):
        import subprocess
        import sys

        stage = self.make_tree(f"{self.key}.stage-dead-owner", 128)
        lease = self.paths.root / f"{self.key}.lease-dead-owner"
        child = subprocess.Popen(
            [sys.executable, "-c", "pass"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        child.wait(timeout=10)
        lease.write_text(
            json.dumps(
                {
                    "schema": install_transaction.STAGE_LEASE_SCHEMA,
                    "pid": child.pid,
                    "host": platform.node(),
                    "token": "dead-build",
                    "stage": str(stage),
                    "destination": str(self.destination),
                }
            ),
            encoding="utf-8",
        )

        report = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=30,
            max_size_bytes=1024,
        )

        self.assertEqual(report.removed, (stage,))
        self.assertEqual(report.reclaimed_bytes, 128)
        self.assertFalse(stage.exists())
        self.assertFalse(lease.exists())

    def test_bounded_cleanup_respects_the_size_limit(self):
        staged = []
        for _ in range(3):
            item = install_transaction.prepare_directory_stage(self.destination)
            (item.stage / "payload").write_bytes(b"x" * 100)
            install_transaction.abandon_directory_stage(item)
            staged.append(item)

        report = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=1,
            max_size_bytes=150,
        )

        self.assertEqual(len(report.removed), 1)
        self.assertEqual(report.reclaimed_bytes, 100)
        self.assertTrue(any(item.stage.exists() for item in staged))
        self.assertTrue(
            any(item.reason == "size limit" for item in report.preserved)
        )

    def test_cleanup_preserves_a_stage_leased_by_another_live_process(self):
        import subprocess
        import sys

        stage = self.paths.root / f"{self.key}.stage-foreign"
        lease = self.paths.root / f"{self.key}.lease-foreign"
        stage.mkdir()
        (stage / "payload").write_bytes(b"x" * 32)
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"]
        )
        try:
            payload = {
                "schema": install_transaction.STAGE_LEASE_SCHEMA,
                "pid": child.pid,
                "host": platform.node(),
                "token": "foreign-build",
                "stage": str(stage),
                "destination": str(self.destination),
            }
            pid_start = install_transaction._process_start(child.pid)
            if pid_start is not None:
                payload["pid_start"] = pid_start
            lease.write_text(json.dumps(payload), encoding="utf-8")

            report = install_transaction.cleanup_orphan_stages(
                self.destination,
                max_age_days=30,
                max_size_bytes=1024,
            )

            self.assertEqual(report.removed, ())
            self.assertTrue(stage.exists())
            self.assertIn(
                "active build lease",
                {item.reason for item in report.preserved},
            )
        finally:
            child.terminate()
            child.wait(timeout=10)
            install_transaction._remove_path(stage)
            try:
                lease.unlink()
            except OSError:
                pass

    def test_cleanup_preserves_a_stage_referenced_by_an_active_journal(self):
        stage = self.paths.root / f"{self.key}.stage-journal"
        stage.mkdir()
        (stage / "payload").write_bytes(b"x" * 8)
        set_age(stage, 5, self.now)
        self.paths.journal.write_text(
            json.dumps(
                {
                    "schema": install_transaction.JOURNAL_SCHEMA,
                    "staging": str(stage),
                }
            ),
            encoding="utf-8",
        )

        report = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )

        self.assertEqual(report.removed, ())
        self.assertTrue(stage.exists())
        self.assertIn(
            "referenced by an active transaction",
            {item.reason for item in report.preserved},
        )

    def test_unleased_stage_waits_for_the_age_limit(self):
        stage = self.paths.root / f"{self.key}.stage-without-lease"
        stage.mkdir()
        (stage / "payload").write_bytes(b"x" * 8)
        set_age(stage, 0.5, self.now)

        young = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )
        self.assertEqual(young.removed, ())
        self.assertIn(
            "younger than 1-day age limit",
            {item.reason for item in young.preserved},
        )

        set_age(stage, 2, self.now)
        old = install_transaction.cleanup_orphan_stages(
            self.destination,
            max_age_days=1,
            max_size_bytes=1024,
            now=self.now,
        )
        self.assertEqual(old.removed, (stage,))
        self.assertFalse(stage.exists())

    def test_cli_cleanup_is_a_dry_run(self):
        old = self.make_tree(f"{self.key}.stage-old", 9)
        set_age(old, 3, self.now)
        before = snapshot(self.root)
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main(
                [
                    "protect",
                    "--cleanup",
                    str(self.destination),
                    "--max-age-days",
                    "1",
                    "--dry-run",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        text = output.getvalue()

        self.assertEqual(code, 0, text)
        payload = json.loads(text)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(
            [item["path"] for item in payload["candidates"]],
            [str(old)],
        )
        self.assertTrue(old.exists())
        self.assertEqual(snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
