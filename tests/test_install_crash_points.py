"""Crash-point coverage for install transaction recovery.

Each test aborts an in-flight install at one named filesystem or metadata
operation, prevents the normal rollback from running (as an abrupt process
death would), and then exercises the crash recovery path.  The recovered
destination must be either the previous or the newly staged install and must
still pass the real health check.
"""

import json
import os
import shutil
import tempfile
import unittest
import zipapp
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from offgrid import install_manifest, install_transaction


def make_bundle(root, *, marker):
    bundle = root / "offgrid"
    (bundle / "offgrid").mkdir(parents=True)
    (bundle / "offgrid" / "__init__.py").write_text(
        '__version__ = "0.1.0"\n', encoding="utf-8"
    )
    (bundle / "offgrid" / "cli.py").write_text(
        f"# source {marker}\n", encoding="utf-8"
    )
    (bundle / "offgrid" / "__main__.py").write_text(
        "print('offgrid 0.1.0')\n", encoding="utf-8"
    )
    (bundle / "launch").mkdir()
    (bundle / "launch" / "offgrid.sh").write_text(
        "#!/bin/sh\n", encoding="utf-8"
    )
    for launcher in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat"):
        (bundle / launcher).write_text("#!/bin/sh\n", encoding="utf-8")
    (bundle / "config.json").write_text('{"offline": true}\n', encoding="utf-8")
    manifest = install_manifest.build_manifest(
        bundle, artifact_kind="full", platform="any"
    )
    install_manifest.write_manifest(bundle, manifest)
    return bundle


def make_pyz(root, *, marker):
    source = root / "pyz-source"
    package = source / "offgrid"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        '__version__ = "0.1.0"\n', encoding="utf-8"
    )
    (package / "cli.py").write_text(f"# source {marker}\n", encoding="utf-8")
    (package / "__main__.py").write_text(
        "print('offgrid 0.1.0')\n", encoding="utf-8"
    )
    (source / "__main__.py").write_text(
        "print('offgrid 0.1.0')\n", encoding="utf-8"
    )
    pyz = root / f"{marker}.pyz"
    zipapp.create_archive(source, target=pyz)
    return pyz


def _same_path(left, right):
    return os.path.abspath(os.fspath(left)) == os.path.abspath(os.fspath(right))


class InstallCrashPointTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def _case_root(self, name):
        root = self.root / name
        root.mkdir()
        return root

    def _directory_install(self, name):
        root = self._case_root(name)
        old = make_bundle(root / "old", marker="old")
        new = make_bundle(root / "new", marker="new")
        device = root / "device"
        device.mkdir()
        destination = device / old.name
        install_transaction.install_directory(old, destination)
        return new, destination

    def _pyz_install(self, name):
        root = self._case_root(name)
        old = make_pyz(root / "old", marker="old")
        new = make_pyz(root / "new", marker="new")
        device = root / "device"
        device.mkdir()
        destination = device / "offgrid.pyz"
        install_transaction.install_file(old, destination)
        return new, destination, old, new

    def _crash_install(
        self,
        install,
        destination,
        *,
        replace=None,
        state_call=None,
        journal_status=None,
        retention=False,
    ):
        """Run *install* with one injected abrupt crash point.

        The regular rollback path is deliberately disabled by making its
        first journal transition fail, leaving the same artifacts a killed
        process would leave.  Recovery is then run without any injection.
        """
        real_journal = install_transaction._write_journal
        real_state = install_transaction._write_state
        real_prune = install_transaction._prune_after_commit
        real_paths = install_transaction.transaction_paths
        state_count = 0

        def fixed_paths(target, transaction_id=None):
            return real_paths(target, "crashed")

        def journal_writer(paths, payload):
            if payload.get("status") == "rolling_back":
                raise OSError("simulated abrupt process death")
            result = real_journal(paths, payload)
            if journal_status is not None and payload.get("status") == journal_status:
                raise KeyboardInterrupt("simulated crash after journal transition")
            return result

        def state_writer(path, payload):
            nonlocal state_count
            result = real_state(path, payload)
            state_count += 1
            if state_call is not None and state_count == state_call:
                raise KeyboardInterrupt("simulated crash after state write")
            return result

        def prune_writer(target):
            result = real_prune(target)
            if retention:
                raise KeyboardInterrupt("simulated crash after retention pass")
            return result

        real_replace = os.replace
        replace_triggered = False

        def replace_writer(source, target, *args, **kwargs):
            nonlocal replace_triggered
            result = real_replace(source, target, *args, **kwargs)
            if (
                not replace_triggered
                and replace is not None
                and _same_path(source, replace[0])
                and _same_path(target, replace[1])
            ):
                replace_triggered = True
                raise KeyboardInterrupt("simulated crash after rename")
            return result

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    install_transaction, "transaction_paths", new=fixed_paths
                )
            )
            stack.enter_context(
                patch.object(
                    install_transaction, "_write_journal", new=journal_writer
                )
            )
            if state_call is not None:
                stack.enter_context(
                    patch.object(
                        install_transaction, "_write_state", new=state_writer
                    )
                )
            if retention:
                stack.enter_context(
                    patch.object(
                        install_transaction, "_prune_after_commit", new=prune_writer
                    )
                )
            if replace is not None:
                stack.enter_context(
                    patch.object(
                        install_transaction.os, "replace", new=replace_writer
                    )
                )
            with self.assertRaises(install_transaction.InstallError):
                install()

        install_transaction._recover_interrupted(destination)
        paths = install_transaction.transaction_paths(destination)
        self.assertFalse(paths.journal.exists())

    def _assert_directory_runnable(self, destination, *, allowed):
        self.assertTrue(destination.is_dir())
        marker = (destination / "offgrid" / "cli.py").read_text(encoding="utf-8")
        self.assertIn(marker, allowed)
        manifest = install_manifest.load_manifest(
            destination / install_manifest.MANIFEST_NAME
        )
        install_transaction.health_check(destination, manifest)

    def _assert_pyz_runnable(self, destination, *, allowed):
        self.assertTrue(destination.is_file())
        with zipfile.ZipFile(destination) as archive:
            marker = archive.read("offgrid/cli.py").decode("utf-8")
        self.assertIn(marker, allowed)
        paths = install_transaction.transaction_paths(destination)
        manifest = install_manifest.load_manifest(
            paths.state_dir / install_manifest.MANIFEST_NAME
        )
        install_transaction.health_check(destination.parent, manifest)

    def test_directory_crash_after_each_rename(self):
        for label, index in (("previous", 0), ("activation", 1)):
            with self.subTest(rename=label):
                new, destination = self._directory_install(f"rename-{label}")
                paths = install_transaction.transaction_paths(
                    destination, "crashed"
                )
                renames = [
                    (destination, paths.previous),
                    (paths.stage, destination),
                ]
                self._crash_install(
                    lambda: install_transaction.install_directory(
                        new, destination, force=True
                    ),
                    destination,
                    replace=renames[index],
                )
                self._assert_directory_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_directory_crash_after_each_state_write(self):
        for index in (1, 2):
            with self.subTest(state_write=index):
                new, destination = self._directory_install(f"state-{index}")
                self._crash_install(
                    lambda: install_transaction.install_directory(
                        new, destination, force=True
                    ),
                    destination,
                    state_call=index,
                )
                self._assert_directory_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_directory_crash_after_each_journal_transition(self):
        for status in ("prepared", "staged", "swapping", "committed"):
            with self.subTest(journal=status):
                new, destination = self._directory_install(f"journal-{status}")
                self._crash_install(
                    lambda: install_transaction.install_directory(
                        new, destination, force=True
                    ),
                    destination,
                    journal_status=status,
                )
                self._assert_directory_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_directory_crash_after_retention_pass(self):
        new, destination = self._directory_install("retention")
        self._crash_install(
            lambda: install_transaction.install_directory(
                new, destination, force=True
            ),
            destination,
            retention=True,
        )
        self._assert_directory_runnable(
            destination, allowed={"# source new\n"}
        )

    def test_directory_crash_during_quarantine(self):
        for label, index in (("tree", 0), ("activation", 1)):
            with self.subTest(quarantine_step=label):
                new, destination = self._directory_install(f"quarantine-{label}")
                (destination / install_transaction.STATE_NAME).write_text(
                    "{not valid json", encoding="utf-8"
                )
                paths = install_transaction.transaction_paths(
                    destination, "crashed"
                )
                renames = [
                    (destination, paths.quarantine),
                    (paths.stage, destination),
                ]
                self._crash_install(
                    lambda: install_transaction.install_directory(
                        new, destination, force=True
                    ),
                    destination,
                    replace=renames[index],
                )
                self._assert_directory_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_directory_crash_after_quarantine_journal_transition(self):
        new, destination = self._directory_install("quarantine-journal")
        (destination / install_transaction.STATE_NAME).write_text(
            "{not valid json", encoding="utf-8"
        )
        self._crash_install(
            lambda: install_transaction.install_directory(
                new, destination, force=True
            ),
            destination,
            journal_status="quarantining",
        )
        self._assert_directory_runnable(
            destination,
            allowed={"# source old\n", "# source new\n"},
        )

    def test_pyz_crash_after_each_rename(self):
        for label, index in (
            ("state", 0),
            ("previous", 1),
            ("activation", 2),
        ):
            with self.subTest(rename=label):
                new, destination, old, _ = self._pyz_install(f"pyz-rename-{label}")
                paths = install_transaction.transaction_paths(
                    destination, "crashed"
                )
                staged_pyz = paths.stage / "root" / destination.name
                renames = [
                    (paths.state_dir, paths.previous_state_dir),
                    (destination, paths.previous),
                    (staged_pyz, destination),
                ]
                self._crash_install(
                    lambda: install_transaction.install_file(
                        new, destination, force=True
                    ),
                    destination,
                    replace=renames[index],
                )
                self._assert_pyz_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_pyz_crash_after_each_state_write(self):
        for index in (1, 2):
            with self.subTest(state_write=index):
                new, destination, old, _ = self._pyz_install(f"pyz-state-{index}")
                self._crash_install(
                    lambda: install_transaction.install_file(
                        new, destination, force=True
                    ),
                    destination,
                    state_call=index,
                )
                self._assert_pyz_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_pyz_crash_after_each_journal_transition(self):
        for status in ("prepared", "staged", "swapping", "committing", "committed"):
            with self.subTest(journal=status):
                new, destination, old, _ = self._pyz_install(f"pyz-journal-{status}")
                self._crash_install(
                    lambda: install_transaction.install_file(
                        new, destination, force=True
                    ),
                    destination,
                    journal_status=status,
                )
                self._assert_pyz_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_pyz_crash_after_retention_pass(self):
        new, destination, old, _ = self._pyz_install("pyz-retention")
        self._crash_install(
            lambda: install_transaction.install_file(
                new, destination, force=True
            ),
            destination,
            retention=True,
        )
        self._assert_pyz_runnable(
            destination, allowed={"# source new\n"}
        )

    def test_pyz_crash_during_quarantine(self):
        for label, index in (
            ("state", 0),
            ("tree", 1),
            ("activation", 2),
        ):
            with self.subTest(quarantine_step=label):
                new, destination, old, _ = self._pyz_install(
                    f"pyz-quarantine-{label}"
                )
                paths = install_transaction.transaction_paths(destination)
                (paths.state_dir / install_transaction.STATE_NAME).write_text(
                    "{not valid json", encoding="utf-8"
                )
                paths = install_transaction.transaction_paths(
                    destination, "crashed"
                )
                staged_pyz = paths.stage / "root" / destination.name
                renames = [
                    (paths.state_dir, paths.quarantine_state_dir),
                    (destination, paths.quarantine),
                    (staged_pyz, destination),
                ]
                self._crash_install(
                    lambda: install_transaction.install_file(
                        new, destination, force=True
                    ),
                    destination,
                    replace=renames[index],
                )
                self._assert_pyz_runnable(
                    destination,
                    allowed={"# source old\n", "# source new\n"},
                )

    def test_pyz_crash_after_quarantine_journal_transition(self):
        new, destination, old, _ = self._pyz_install("pyz-quarantine-journal")
        paths = install_transaction.transaction_paths(destination)
        (paths.state_dir / install_transaction.STATE_NAME).write_text(
            "{not valid json", encoding="utf-8"
        )
        self._crash_install(
            lambda: install_transaction.install_file(
                new, destination, force=True
            ),
            destination,
            journal_status="quarantining",
        )
        self._assert_pyz_runnable(
            destination,
            allowed={"# source old\n", "# source new\n"},
        )

    def _prepare_swap_recovery(self, name):
        """Create a journal whose previous tree has already been moved aside."""
        new, destination = self._directory_install(name)
        paths = install_transaction.transaction_paths(
            destination, "recovery-crash"
        )
        paths.root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(new, paths.stage)
        old_state = json.loads(
            (destination / install_transaction.STATE_NAME).read_text(
                encoding="utf-8"
            )
        )
        manifest = install_manifest.load_manifest(
            destination / install_manifest.MANIFEST_NAME
        )
        os.replace(destination, paths.previous)
        install_transaction._write_journal(
            paths,
            {
                "schema": install_transaction.JOURNAL_SCHEMA,
                "transaction_id": "recovery-crash",
                "status": "swapping",
                "kind": "directory",
                "destination": str(destination),
                "staging": str(paths.stage),
                "previous": str(paths.previous),
                "previous_install": {
                    "install_id": old_state["install_id"]
                },
                "manifest_digest": install_manifest.manifest_digest(manifest),
            },
        )
        return paths, destination

    def test_recovery_restart_after_replace_crash(self):
        paths, destination = self._prepare_swap_recovery("recovery-replace")
        real_replace = install_transaction.os.replace

        def crash_after_replace(source, target):
            real_replace(source, target)
            raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction.os,
            "replace",
            side_effect=crash_after_replace,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_directory_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())
        events = install_transaction._read_journal_audit(paths)
        self.assertIn(
            "recovery-completed", [event.get("event") for event in events]
        )

    def test_recovery_restart_after_stage_remove_crash(self):
        paths, destination = self._prepare_swap_recovery("recovery-remove")
        real_remove = install_transaction._remove_path

        def crash_after_stage_remove(path):
            real_remove(path)
            if path == paths.stage:
                raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_remove_path",
            side_effect=crash_after_stage_remove,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_directory_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())

    def _prepare_candidate_recovery(self, name):
        """Create a journal whose candidate is activated and needs a state write."""
        new, destination = self._directory_install(name)
        paths = install_transaction.transaction_paths(
            destination, "recovery-crash"
        )
        paths.root.mkdir(parents=True, exist_ok=True)
        old_state = json.loads(
            (destination / install_transaction.STATE_NAME).read_text(
                encoding="utf-8"
            )
        )
        old_manifest = install_manifest.load_manifest(
            destination / install_manifest.MANIFEST_NAME
        )
        os.replace(destination, paths.previous)
        shutil.copytree(new, destination)
        manifest = install_manifest.load_manifest(
            destination / install_manifest.MANIFEST_NAME
        )
        digest = install_manifest.manifest_digest(manifest)
        install_transaction._write_state(
            destination,
            install_transaction._state_payload(
                destination,
                manifest,
                transaction_id="recovery-crash",
                install_id="candidate",
                previous={
                    "install_id": old_state["install_id"],
                    "manifest_digest": install_manifest.manifest_digest(
                        old_manifest
                    ),
                },
                status="committed",
            ),
        )
        install_transaction._write_journal(
            paths,
            {
                "schema": install_transaction.JOURNAL_SCHEMA,
                "transaction_id": "recovery-crash",
                "status": "committing",
                "kind": "directory",
                "destination": str(destination),
                "staging": str(paths.stage),
                "previous": str(paths.previous),
                "previous_install": {
                    "install_id": old_state["install_id"],
                    "manifest_digest": install_manifest.manifest_digest(
                        old_manifest
                    ),
                },
                "manifest_digest": digest,
                "install_id": "candidate",
            },
        )
        return paths, destination

    def test_recovery_restart_after_candidate_state_write_crash(self):
        paths, destination = self._prepare_candidate_recovery(
            "recovery-candidate-state"
        )
        real_state = install_transaction._write_state

        def crash_after_state_write(path, payload, name=None):
            real_state(path, payload, name) if name is not None else real_state(
                path, payload
            )
            raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_write_state",
            side_effect=crash_after_state_write,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_directory_runnable(
            destination, allowed={"# source new\n"}
        )
        self.assertFalse(paths.journal.exists())

    def test_recovery_restart_after_journal_cleanup_crash(self):
        paths, destination = self._prepare_swap_recovery("recovery-cleanup")

        def crash_before_cleanup(current_paths):
            raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_finish_recovery",
            side_effect=crash_before_cleanup,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_directory_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())

    def _prepare_file_swap_recovery(self, name):
        """Create a file journal whose previous pyz has already been moved aside."""
        new, destination, old, _ = self._pyz_install(name)
        paths = install_transaction.transaction_paths(
            destination, "recovery-crash"
        )
        paths.root.mkdir(parents=True, exist_ok=True)
        stage_root = paths.stage / "root"
        stage_root.mkdir(parents=True)
        shutil.copy2(new, stage_root / destination.name)
        manifest = install_transaction._pyz_manifest(
            stage_root, destination.name
        )
        old_state = json.loads(
            (paths.state_dir / install_transaction.STATE_NAME).read_text(
                encoding="utf-8"
            )
        )
        os.replace(paths.state_dir, paths.previous_state_dir)
        os.replace(destination, paths.previous)
        install_transaction._write_journal(
            paths,
            install_transaction._journal_payload(
                paths,
                status="swapping",
                kind="file",
                manifest_digest=install_manifest.manifest_digest(manifest),
                install_id="candidate",
                artifact=manifest.get("artifact") or {},
                previous={"install_id": old_state["install_id"]},
                manifest_path=str(
                    paths.state_dir / install_manifest.MANIFEST_NAME
                ),
            ),
        )
        return paths, destination

    def _prepare_file_candidate_recovery(self, name):
        """Create a file journal whose candidate is activated and needs a state write."""
        new, destination, old, _ = self._pyz_install(name)
        paths = install_transaction.transaction_paths(
            destination, "recovery-crash"
        )
        paths.root.mkdir(parents=True, exist_ok=True)
        stage_root = paths.stage / "root"
        stage_root.mkdir(parents=True)
        shutil.copy2(new, stage_root / destination.name)
        manifest = install_transaction._pyz_manifest(
            stage_root, destination.name
        )
        digest = install_manifest.manifest_digest(manifest)
        old_state = json.loads(
            (paths.state_dir / install_transaction.STATE_NAME).read_text(
                encoding="utf-8"
            )
        )
        old_manifest = install_manifest.load_manifest(
            paths.state_dir / install_manifest.MANIFEST_NAME
        )
        previous = {
            "install_id": old_state["install_id"],
            "manifest_digest": install_manifest.manifest_digest(old_manifest),
        }
        os.replace(paths.state_dir, paths.previous_state_dir)
        os.replace(destination, paths.previous)
        os.replace(stage_root / destination.name, destination)
        paths.state_dir.mkdir()
        shutil.copy2(
            stage_root / install_manifest.MANIFEST_NAME,
            paths.state_dir / install_manifest.MANIFEST_NAME,
        )
        install_transaction._write_state(
            paths.state_dir,
            install_transaction._state_payload(
                destination,
                manifest,
                transaction_id="recovery-crash",
                install_id="candidate",
                previous=previous,
                status="committed",
            ),
        )
        install_transaction._write_journal(
            paths,
            install_transaction._journal_payload(
                paths,
                status="committing",
                kind="file",
                manifest_digest=digest,
                install_id="candidate",
                artifact=manifest.get("artifact") or {},
                previous=previous,
                manifest_path=str(
                    paths.state_dir / install_manifest.MANIFEST_NAME
                ),
            ),
        )
        return paths, destination

    def test_file_recovery_restart_after_replace_crash(self):
        paths, destination = self._prepare_file_swap_recovery(
            "pyz-recovery-replace"
        )
        real_replace = install_transaction.os.replace

        def crash_after_replace(source, target, *args, **kwargs):
            result = real_replace(source, target, *args, **kwargs)
            if _same_path(target, destination):
                raise KeyboardInterrupt("simulated death during recovery")
            return result

        with patch.object(
            install_transaction.os,
            "replace",
            side_effect=crash_after_replace,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_pyz_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())
        events = install_transaction._read_journal_audit(paths)
        self.assertIn(
            "recovery-completed", [event.get("event") for event in events]
        )

    def test_file_recovery_restart_after_stage_remove_crash(self):
        paths, destination = self._prepare_file_swap_recovery(
            "pyz-recovery-remove"
        )
        real_remove = install_transaction._remove_path

        def crash_after_stage_remove(path):
            real_remove(path)
            if path == paths.stage:
                raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_remove_path",
            side_effect=crash_after_stage_remove,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_pyz_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())

    def test_file_recovery_restart_after_candidate_state_write_crash(self):
        paths, destination = self._prepare_file_candidate_recovery(
            "pyz-recovery-candidate-state"
        )
        real_state = install_transaction._write_state

        def crash_after_state_write(root, payload, name=None):
            if name is None:
                real_state(root, payload)
            else:
                real_state(root, payload, name)
            raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_write_state",
            side_effect=crash_after_state_write,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_pyz_runnable(
            destination, allowed={"# source new\n"}
        )
        self.assertFalse(paths.journal.exists())

    def test_file_recovery_restart_after_journal_cleanup_crash(self):
        paths, destination = self._prepare_file_swap_recovery(
            "pyz-recovery-cleanup"
        )

        def crash_before_cleanup(current_paths):
            raise KeyboardInterrupt("simulated death during recovery")

        with patch.object(
            install_transaction,
            "_finish_recovery",
            side_effect=crash_before_cleanup,
        ):
            with self.assertRaises(KeyboardInterrupt):
                install_transaction._recover_interrupted(destination)

        self.assertTrue(paths.journal.exists())
        install_transaction._recover_interrupted(destination)
        self._assert_pyz_runnable(
            destination, allowed={"# source old\n"}
        )
        self.assertFalse(paths.journal.exists())
