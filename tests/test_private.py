import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.memory import MemoryStore
from offgrid.private import (
    _sddl_from_save_text,
    _sddl_owner_only,
    _windows_owner_only_sddl,
    _windows_identity,
    _windows_owner_sid,
    append_private_text,
    create_private_file,
    ensure_private_dir,
    restore_windows_acl,
    tighten_windows_acl,
    validate_windows_acl_snapshot,
    windows_acl_owner_only,
    windows_acl_snapshot,
    write_private_text,
)
from offgrid.session import SessionLog


def _grant_everyone(path: Path, *, directory: bool = True) -> None:
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    icacls = Path(system_root) / "System32" / "icacls.exe"
    spec = "*S-1-1-0:(OI)(CI)F" if directory else "*S-1-1-0:F"
    subprocess.run(
        [str(icacls), str(path), "/grant", spec],
        check=True,
        capture_output=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class WindowsSaveTextTests(unittest.TestCase):
    def test_drive_letter_path_line_is_not_mistaken_for_sddl(self):
        text = (
            "D:\\offgrid\\.offgrid\r\n"
            "D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)\r\n"
        )
        self.assertEqual(
            _sddl_from_save_text(text),
            "D:PAI(A;OICI;FA;;;S-1-5-21-1-2-3-1001)",
        )

    def test_no_access_control_and_missing_dacl(self):
        self.assertEqual(
            _sddl_from_save_text("C:\\state\r\nD:NO_ACCESS_CONTROL\r\n"),
            "D:NO_ACCESS_CONTROL",
        )
        self.assertIsNone(_sddl_from_save_text("C:\\state\r\n"))

    def test_local_administrator_alias_matches_current_account_sid(self):
        sddl = "D:P(A;OICI;FA;;;LA)"
        self.assertIs(_sddl_owner_only(sddl, "S-1-5-21-1-2-3-500"), True)
        self.assertIs(_sddl_owner_only(sddl, "S-1-5-21-1-2-3-1001"), False)


class WindowsOwnerOnlySddlTests(unittest.TestCase):
    def test_owner_only_sddl_is_protected_and_names_only_the_account_sid(self):
        sid = "S-1-5-21-1-2-3-1001"
        directory = _windows_owner_only_sddl(sid, True)
        self.assertEqual(
            directory,
            "O:S-1-5-21-1-2-3-1001D:P(A;OICI;FA;;;S-1-5-21-1-2-3-1001)",
        )
        file_acl = _windows_owner_only_sddl(sid, False)
        self.assertEqual(
            file_acl,
            "O:S-1-5-21-1-2-3-1001D:P(A;;FA;;;S-1-5-21-1-2-3-1001)",
        )
        for sddl in (directory, file_acl):
            self.assertIn("D:P", sddl)
            self.assertNotIn("S-1-1-0", sddl)
            self.assertNotIn("S-1-5-32", sddl)


@unittest.skipUnless(os.name == "posix", "POSIX permissions only")
class PrivatePermissionTests(unittest.TestCase):
    def test_state_directory_and_files_are_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            ensure_private_dir(state)
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)

            text = state / "note.txt"
            write_private_text(text, "private\n")
            self.assertEqual(stat.S_IMODE(text.stat().st_mode), 0o600)

            append_private_text(text, "more\n")
            self.assertEqual(stat.S_IMODE(text.stat().st_mode), 0o600)

            empty = state / "empty"
            create_private_file(empty)
            self.assertEqual(stat.S_IMODE(empty.stat().st_mode), 0o600)

    def test_new_parent_directories_are_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid" / "command-center" / "security-undos"
            ensure_private_dir(state)
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(state.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(state.parent.parent.stat().st_mode), 0o700)

    def test_existing_state_directory_is_hardened(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            state.mkdir()
            os.chmod(state, 0o755)
            ensure_private_dir(state / "command-center")
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are unavailable")
    def test_private_write_replaces_a_symlink_instead_of_following_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            ensure_private_dir(state)
            victim = root / "victim.txt"
            victim.write_text("do not change\n", encoding="utf-8")
            target = state / "note.txt"
            target.symlink_to(victim)
            write_private_text(target, "private\n")
            self.assertEqual(victim.read_text(encoding="utf-8"), "do not change\n")
            self.assertFalse(target.is_symlink())
            self.assertEqual(target.read_text(encoding="utf-8"), "private\n")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_memory_and_session_state_are_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = MemoryStore(root / ".offgrid" / "memory.db")
            self.addCleanup(memory.close)
            self.assertEqual(stat.S_IMODE((root / ".offgrid").stat().st_mode), 0o700)
            self.assertEqual(
                stat.S_IMODE((root / ".offgrid" / "memory.db").stat().st_mode), 0o600
            )
            session = SessionLog(root, ".offgrid")
            session.event("test", {"ok": True})
            self.assertEqual(stat.S_IMODE(session.path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(session.path.parent.stat().st_mode), 0o700)


@unittest.skipUnless(os.name == "nt", "Windows ACLs only")
class WindowsPrivateAclTests(unittest.TestCase):
    def test_new_state_directories_and_children_are_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            leaf = state / "command-center" / "security-undos"
            ensure_private_dir(leaf)
            for path in (state, state / "command-center", leaf):
                self.assertIs(windows_acl_owner_only(path), True, path)
            note = state / "note.txt"
            write_private_text(note, "private\n")
            self.assertIs(windows_acl_owner_only(note), True)
            child = leaf / "child"
            ensure_private_dir(child)
            self.assertIs(windows_acl_owner_only(child), True)
            child_file = child / "undo.json"
            write_private_text(child_file, "{}\n")
            self.assertIs(windows_acl_owner_only(child_file), True)

    def test_existing_loose_state_directory_is_detected_and_hardened(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            command = state / "command-center"
            command.mkdir(parents=True)
            profile = command / "profile.json"
            profile.write_text("{}\n", encoding="utf-8")
            _grant_everyone(state)
            _grant_everyone(command)
            self.assertIs(windows_acl_owner_only(state), False)
            self.assertIs(windows_acl_owner_only(command), False)
            self.assertIs(windows_acl_owner_only(profile), False)
            ensure_private_dir(command)
            self.assertIs(windows_acl_owner_only(state), True)
            self.assertIs(windows_acl_owner_only(command), True)
            self.assertIs(windows_acl_owner_only(profile), True)

    def test_unrelated_output_directory_is_not_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exports = Path(tmp) / "exports"
            exports.mkdir()
            _grant_everyone(exports)
            ensure_private_dir(exports)
            self.assertIs(windows_acl_owner_only(exports), False)

    def test_other_owner_is_not_reported_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            ensure_private_dir(state)
            _name, sid = _windows_identity()
            self.assertEqual(_windows_owner_sid(state), sid)
            with mock.patch(
                "offgrid.private._windows_owner_sid",
                return_value="S-1-5-21-0-0-0-9999",
            ):
                self.assertIs(windows_acl_owner_only(state), False)
            with mock.patch("offgrid.private._windows_owner_sid", return_value=None):
                self.assertIsNone(windows_acl_owner_only(state))

    def test_unavailable_identity_reports_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            state.mkdir()
            with mock.patch(
                "offgrid.private._windows_identity", return_value=("user", None)
            ):
                self.assertIsNone(windows_acl_owner_only(state))

    def test_snapshot_tighten_restore_roundtrip_for_folder_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / ".offgrid"
            command = state / "command-center"
            command.mkdir(parents=True)
            profile = command / "profile.json"
            profile.write_text('{"ok": true}\n', encoding="utf-8")
            _grant_everyone(state)
            _grant_everyone(command)
            _grant_everyone(profile, directory=False)
            self.assertIs(windows_acl_owner_only(state), False)
            self.assertIs(windows_acl_owner_only(profile), False)
            before_state = windows_acl_snapshot(state)
            before_profile = windows_acl_snapshot(profile)
            self.assertIsNotNone(before_state)
            self.assertIsNotNone(before_profile)
            self.assertEqual(validate_windows_acl_snapshot(before_state), before_state)

            self.assertIs(tighten_windows_acl(state), True)
            self.assertIs(tighten_windows_acl(profile), True)
            self.assertIs(windows_acl_owner_only(state), True)
            self.assertIs(windows_acl_owner_only(profile), True)

            self.assertIs(restore_windows_acl(state, before_state), True)
            self.assertIs(restore_windows_acl(profile, before_profile), True)
            self.assertIs(windows_acl_owner_only(state), False)
            self.assertIs(windows_acl_owner_only(profile), False)
            after_state = windows_acl_snapshot(state)
            after_profile = windows_acl_snapshot(profile)
            self.assertEqual(after_state, before_state)
            self.assertEqual(after_profile, before_profile)

    def test_ensure_private_dir_hardens_again_after_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / ".offgrid"
            state.mkdir()
            before = windows_acl_snapshot(state)
            self.assertIsNotNone(before)
            ensure_private_dir(state)
            self.assertIs(windows_acl_owner_only(state), True)
            self.assertIs(restore_windows_acl(state, before), True)
            self.assertIs(windows_acl_owner_only(state), False)
            ensure_private_dir(state)
            self.assertIs(windows_acl_owner_only(state), True)

    def test_snapshot_helpers_refuse_missing_links_and_bad_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing"
            self.assertIsNone(windows_acl_snapshot(missing))
            self.assertFalse(tighten_windows_acl(missing))
            self.assertFalse(restore_windows_acl(missing, {"version": 1}))
            state = root / ".offgrid"
            state.mkdir()
            link = root / "link"
            try:
                link.symlink_to(state, target_is_directory=True)
            except (OSError, NotImplementedError):
                return
            self.assertIsNone(windows_acl_snapshot(link))
            self.assertFalse(tighten_windows_acl(link))
            self.assertIsNone(validate_windows_acl_snapshot({"version": 2}))

    def test_sddl_owner_only_accepts_builtin_account_aliases(self):
        runner_admin = "S-1-5-21-1326781838-1725453237-3268527573-500"
        self.assertIs(_sddl_owner_only("D:PAI(A;OICI;FA;;;LA)", runner_admin), True)
        other = "S-1-5-21-1326781838-1725453237-3268527573-1001"
        self.assertIs(_sddl_owner_only("D:PAI(A;OICI;FA;;;LA)", other), False)
        self.assertIs(_sddl_owner_only("D:P(A;;FA;;;BA)", "S-1-5-32-544"), True)


if __name__ == "__main__":
    unittest.main()
