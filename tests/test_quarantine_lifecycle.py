"""Quarantine metadata, inspection and age-based retention tests."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import install_transaction
from offgrid.cli import main
from tests.test_install_crash_points import make_pyz
from tests.test_install_transaction import make_bundle


def set_age(path: Path, days: float, now: float) -> None:
    stamp = now - days * 86400.0
    try:
        os.utime(path, (stamp, stamp), follow_symlinks=False)
    except NotImplementedError:
        os.utime(path, (stamp, stamp))


class QuarantineLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.device = self.root / "device"
        self.device.mkdir()
        self.destination = self.device / "offgrid-usb"
        self.now = time.time()

    def _install_three(self):
        reports = []
        for index in range(3):
            bundle = make_bundle(self.root / f"bundle-{index}", marker=str(index))
            if self.destination.exists():
                (self.destination / install_transaction.STATE_NAME).write_text(
                    "{not valid json", encoding="utf-8"
                )
            reports.append(
                install_transaction.install_directory(
                    bundle,
                    self.destination,
                    force=bool(index),
                )
            )
        return reports

    def test_metadata_and_inventory_describe_a_quarantine(self):
        reports = self._install_three()
        first_paths = install_transaction.transaction_paths(
            self.destination, reports[1].transaction_id
        )
        metadata = json.loads(
            first_paths.quarantine_metadata.read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["schema"], install_transaction.QUARANTINE_SCHEMA)
        self.assertEqual(metadata["transaction_id"], reports[1].transaction_id)
        self.assertEqual(metadata["kind"], "directory")
        self.assertEqual(metadata["status"], "quarantined")
        self.assertIn("install state", metadata["reason"])
        self.assertTrue(metadata["source"]["manifest_present"])

        inventory = install_transaction.quarantine_inventory(self.destination)
        self.assertTrue(inventory.ok, inventory.errors)
        records = {record.transaction_id: record for record in inventory.quarantines}
        first = records[reports[1].transaction_id]
        second = records[reports[2].transaction_id]
        self.assertTrue(first.present)
        self.assertTrue(first.metadata_valid)
        self.assertIn("install state", first.reason)
        self.assertGreater(first.bytes, 0)
        self.assertTrue(first.metadata_path and first.metadata_path.is_file())
        self.assertFalse(first.latest)
        self.assertTrue(second.latest)
        self.assertEqual(second.retention, "active")
        self.assertEqual(inventory.latest, second.path)

    def test_retention_prunes_old_trees_but_keeps_metadata(self):
        reports = self._install_three()
        old_paths = install_transaction.transaction_paths(
            self.destination, reports[1].transaction_id
        )
        latest_paths = install_transaction.transaction_paths(
            self.destination, reports[2].transaction_id
        )
        set_age(old_paths.quarantine, 40, self.now)

        plan = install_transaction.prune_quarantines(
            self.destination,
            max_age_days=30,
            dry_run=True,
            now=self.now,
        )
        self.assertTrue(plan.ok, plan.errors)
        self.assertTrue(plan.dry_run)
        self.assertIn(old_paths.quarantine, plan.pruned)
        self.assertIn(latest_paths.quarantine, plan.kept)
        self.assertTrue(old_paths.quarantine.exists())

        result = install_transaction.prune_quarantines(
            self.destination,
            max_age_days=30,
            dry_run=False,
            now=self.now,
        )
        self.assertTrue(result.ok, result.errors)
        self.assertFalse(old_paths.quarantine.exists())
        self.assertTrue(latest_paths.quarantine.exists())
        self.assertTrue(old_paths.quarantine_metadata.is_file())
        self.assertIn(old_paths.quarantine_metadata, result.metadata_retained)
        metadata = json.loads(
            old_paths.quarantine_metadata.read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["status"], "pruned")
        self.assertTrue(metadata["pruned_at"])

        inventory = install_transaction.quarantine_inventory(
            self.destination, now=self.now
        )
        records = {record.transaction_id: record for record in inventory.quarantines}
        old = records[reports[1].transaction_id]
        self.assertFalse(old.present)
        self.assertTrue(old.metadata_valid)
        self.assertEqual(old.retention, "metadata-only")
        self.assertIn(reports[1].transaction_id, old.metadata_path.name)
        self.assertTrue(inventory.latest and inventory.latest.exists())

    def test_active_quarantine_is_never_pruned_by_age(self):
        reports = self._install_three()
        latest_paths = install_transaction.transaction_paths(
            self.destination, reports[2].transaction_id
        )
        set_age(latest_paths.quarantine, 400, self.now)
        if latest_paths.state_dir.exists():
            set_age(latest_paths.state_dir, 400, self.now)
        (self.destination / install_transaction.STATE_NAME).write_text(
            json.dumps(
                {
                    "schema": install_transaction.STATE_SCHEMA,
                    "status": "committed",
                    "install_id": "current",
                    "manifest_digest": "digest",
                    "quarantine": str(latest_paths.quarantine),
                    "quarantine_state_dir": "",
                }
            ),
            encoding="utf-8",
        )

        result = install_transaction.prune_quarantines(
            self.destination,
            max_age_days=1,
            dry_run=False,
            now=self.now,
        )

        self.assertTrue(result.ok, result.errors)
        self.assertTrue(latest_paths.quarantine.exists())
        inventory = install_transaction.quarantine_inventory(
            self.destination, now=self.now
        )
        current = next(
            record
            for record in inventory.quarantines
            if record.transaction_id == reports[2].transaction_id
        )
        self.assertTrue(current.referenced)
        self.assertIn(current.retention, {"active", "retained-latest"})

    def test_commit_retention_removes_aged_quarantine_automatically(self):
        reports = self._install_three()
        old_paths = install_transaction.transaction_paths(
            self.destination, reports[1].transaction_id
        )
        set_age(old_paths.quarantine, 40, self.now)

        newer = make_bundle(self.root / "bundle-newer", marker="newer")
        install_transaction.install_directory(
            newer, self.destination, force=True
        )

        self.assertFalse(old_paths.quarantine.exists())
        self.assertTrue(old_paths.quarantine_metadata.is_file())
        metadata = json.loads(
            old_paths.quarantine_metadata.read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["status"], "pruned")
        self.assertTrue(
            install_transaction.transaction_paths(
                self.destination, reports[2].transaction_id
            ).quarantine.exists()
        )

    def test_pyz_quarantine_metadata_tracks_the_sidecar(self):
        old = make_pyz(self.root / "old", marker="old")
        new = make_pyz(self.root / "new", marker="new")
        destination = self.device / "offgrid.pyz"
        install_transaction.install_file(old, destination)
        paths = install_transaction.transaction_paths(destination)
        (paths.state_dir / install_transaction.STATE_NAME).write_text(
            "{not valid json", encoding="utf-8"
        )

        report = install_transaction.install_file(
            new, destination, force=True
        )
        paths = install_transaction.transaction_paths(
            destination, report.transaction_id
        )
        self.assertTrue(paths.quarantine.is_file())
        self.assertTrue(paths.quarantine_state_dir.is_dir())
        metadata = json.loads(
            paths.quarantine_metadata.read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["kind"], "file")
        self.assertEqual(metadata["quarantine_state_dir"], str(paths.quarantine_state_dir))
        inventory = install_transaction.quarantine_inventory(destination)
        record = next(
            item
            for item in inventory.quarantines
            if item.transaction_id == report.transaction_id
        )
        self.assertEqual(record.kind, "file")
        self.assertTrue(record.present)
        self.assertTrue(record.state_dir and record.state_dir.is_dir())

    def test_cli_status_and_cleanup_report_the_lifecycle(self):
        reports = self._install_three()
        old_paths = install_transaction.transaction_paths(
            self.destination, reports[1].transaction_id
        )
        set_age(old_paths.quarantine, 40, self.now)

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main(
                [
                    "protect",
                    "--quarantine-status",
                    str(self.destination),
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        inventory = json.loads(output.getvalue())
        self.assertTrue(inventory["ok"])
        self.assertEqual(len(inventory["quarantines"]), 2)
        self.assertTrue(inventory["latest"])

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main(
                [
                    "protect",
                    "--quarantine-cleanup",
                    str(self.destination),
                    "--max-age-days",
                    "30",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        plan = json.loads(output.getvalue())
        self.assertTrue(plan["dry_run"])
        self.assertIn(str(old_paths.quarantine), plan["pruned"])
        self.assertTrue(old_paths.quarantine.exists())

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main(
                [
                    "protect",
                    "--quarantine-cleanup",
                    str(self.destination),
                    "--max-age-days",
                    "30",
                    "--apply",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        applied = json.loads(output.getvalue())
        self.assertFalse(applied["dry_run"])
        self.assertFalse(old_paths.quarantine.exists())
        self.assertTrue(old_paths.quarantine_metadata.exists())


if __name__ == "__main__":
    unittest.main()
