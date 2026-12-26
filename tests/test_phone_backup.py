import json
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from offgrid import phone_backup, vault
from offgrid.phone_backup import (
    HEADER,
    BackupError,
    create_backup,
    inspect_backup,
    restore_backup,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "correct horse battery staple"
PRIVATE_CHAT = "PRIVATE-CHAT-TEXT-12345"
PRIVATE_MEMORY = "PRIVATE-MEMORY-TEXT-67890"
PRIVATE_PEER = "PRIVATE-PEER-TOKEN-abcdef"
PRIVATE_KEY = "PRIVATE-STUDIO-ACCESS-KEY"
PRIVATE_SERVER_TOKEN = "PRIVATE-FLEET-SERVER-TOKEN"


def _make_sqlite(path: Path, text: str) -> None:
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("CREATE TABLE lessons (id INTEGER PRIMARY KEY, text TEXT)")
        connection.execute("INSERT INTO lessons (text) VALUES (?)", (text,))
        connection.commit()
    finally:
        connection.close()


def _make_source(root: Path, state: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    (root / "config.json").write_text('{"fleet": true, "theme": "dark"}\n', encoding="utf-8")
    (root / "MODEL.txt").write_text("Qwen-Phone\n", encoding="utf-8")
    offgrid = root / ".offgrid"
    offgrid.mkdir(exist_ok=True)
    (offgrid / "studio-chats.json").write_text(
        json.dumps({"conversations": [{"title": "Brakes", "text": PRIVATE_CHAT}]}),
        encoding="utf-8",
    )
    _make_sqlite(offgrid / "memory.db", PRIVATE_MEMORY)
    (offgrid / "fleet.json").write_text(
        json.dumps(
            {
                "peers": [
                    {
                        "name": "desk",
                        "url": "http://192.168.1.20:8776",
                        "token": PRIVATE_PEER,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    guides = offgrid / "guides"
    guides.mkdir(exist_ok=True)
    (guides / "brake-job.md").write_text("# Brake job\n\nSteps.\n", encoding="utf-8")
    (offgrid / "wall-lock.json").write_text('{"locked": true}\n', encoding="utf-8")
    (offgrid / "hub-pairing.json").write_text('{"devices": []}\n', encoding="utf-8")

    # These must NOT be included.
    (offgrid / "studio-key").write_text(PRIVATE_KEY + "\n", encoding="utf-8")
    (offgrid / "fleet-token").write_text(PRIVATE_SERVER_TOKEN + "\n", encoding="utf-8")
    (offgrid / "studio-hub.log").write_text("log line\n", encoding="utf-8")
    (offgrid / "supervisor.pid").write_text("1234\n", encoding="utf-8")
    for directory in ("phone-tls", "studio-tls", "voice", "research-cache", "logs"):
        folder = offgrid / directory
        folder.mkdir()
        (folder / "private.key").write_text("TLS-PRIVATE-KEY\n", encoding="utf-8")
        (folder / "blob.bin").write_text("CACHE-BLOB\n", encoding="utf-8")
    models = root / "models"
    models.mkdir()
    (models / "big.gguf").write_bytes(b"M" * 4096)
    runtime = root / "runtime"
    runtime.mkdir()
    (runtime / "python").write_text("runtime\n", encoding="utf-8")
    (root / "logs").mkdir()
    (root / "logs" / "studio.log").write_text("runtime log\n", encoding="utf-8")

    # Hub state settings are included; keys, sessions, logs and markers are not.
    (state / "hub-mode").write_text("chat-only\n", encoding="utf-8")
    (state / "fleet-mode").write_text("fleet\n", encoding="utf-8")
    (state / "session-limits").write_text("idle=604800\nttl=2592000\n", encoding="utf-8")
    (state / "charge-config.json").write_text(
        '{"stop": 80, "resume": 75}\n', encoding="utf-8"
    )
    (state / "studio-key").write_text(PRIVATE_KEY + "\n", encoding="utf-8")
    (state / "studio-sessions.json").write_text('{"sessions": {}}\n', encoding="utf-8")
    (state / "studio-hub.log").write_text("hub log\n", encoding="utf-8")
    (state / "supervisor.pid").write_text("999\n", encoding="utf-8")
    (state / "battery-pause").write_text("low battery\n", encoding="utf-8")


def _tar_bytes(members):
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for member in members:
            archive.addfile(member["info"], BytesIO(member.get("data", b"")))
    return buffer.getvalue()


def _member(name, data=b"", *, kind=tarfile.REGTYPE, linkname=""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = linkname
    info.mode = 0o600
    info.size = len(data) if kind == tarfile.REGTYPE else 0
    return {"info": info, "data": data}


def _write_raw_backup(path: Path, members) -> None:
    payload = _tar_bytes(members)
    path.write_bytes(HEADER + vault.seal(payload, PASSWORD))


@unittest.skipUnless(vault.available(), "openssl is not installed")
class RoundTripTests(unittest.TestCase):
    def test_backup_and_restore_keep_state_and_leave_secrets_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "source"
            state = base / "hub-state"
            _make_source(root, state)
            archive = base / "phone-backup.ogbackup"
            result = create_backup(root, archive, PASSWORD, state_dir=state)
            self.assertEqual(result, archive)
            raw = archive.read_bytes()
            self.assertTrue(raw.startswith(b"OGBACKUP1\x01"))
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o600)
            for marker in (
                PRIVATE_CHAT.encode(),
                PRIVATE_MEMORY.encode(),
                PRIVATE_PEER.encode(),
                PRIVATE_KEY.encode(),
                PRIVATE_SERVER_TOKEN.encode(),
            ):
                self.assertNotIn(marker, raw)

            manifest = inspect_backup(archive, PASSWORD)
            self.assertEqual(manifest["schema"], "offgrid.phone-backup/1")
            listed = {
                f"{item['section']}/{item['path']}" for item in manifest["files"]
            }
            expected = {
                "workspace/config.json",
                "workspace/MODEL.txt",
                "workspace/.offgrid/studio-chats.json",
                "workspace/.offgrid/memory.db",
                "workspace/.offgrid/fleet.json",
                "workspace/.offgrid/guides/brake-job.md",
                "workspace/.offgrid/wall-lock.json",
                "workspace/.offgrid/hub-pairing.json",
                "hub-state/hub-mode",
                "hub-state/fleet-mode",
                "hub-state/session-limits",
                "hub-state/charge-config.json",
            }
            self.assertEqual(listed, expected)
            for forbidden in (
                "models/",
                "runtime/",
                "logs/",
                "studio-key",
                "fleet-token",
                "studio-sessions.json",
                "battery-pause",
                ".log",
                ".pid",
                "phone-tls",
                "voice",
                "research-cache",
            ):
                self.assertFalse(any(forbidden in path for path in listed), forbidden)

            dest = base / "new-phone"
            dest_state = base / "new-hub-state"
            summary = restore_backup(
                archive, dest, PASSWORD, state_dir=dest_state
            )
            self.assertEqual(summary["files"], len(expected))
            self.assertEqual(summary["workspace_files"], 8)
            self.assertEqual(summary["hub_state_files"], 4)
            self.assertEqual(summary["state_dir"], str(dest_state))
            self.assertEqual(
                (dest / "config.json").read_text(encoding="utf-8"),
                '{"fleet": true, "theme": "dark"}\n',
            )
            self.assertEqual(
                (dest / "MODEL.txt").read_text(encoding="utf-8"), "Qwen-Phone\n"
            )
            chat = json.loads(
                (dest / ".offgrid" / "studio-chats.json").read_text(encoding="utf-8")
            )
            self.assertEqual(chat["conversations"][0]["text"], PRIVATE_CHAT)
            self.assertEqual(
                (dest / ".offgrid" / "guides" / "brake-job.md").read_text(
                    encoding="utf-8"
                ),
                "# Brake job\n\nSteps.\n",
            )
            connection = sqlite3.connect(str(dest / ".offgrid" / "memory.db"))
            try:
                row = connection.execute("SELECT text FROM lessons").fetchone()
            finally:
                connection.close()
            self.assertEqual(row[0], PRIVATE_MEMORY)
            self.assertEqual(
                (dest_state / "charge-config.json").read_text(encoding="utf-8"),
                '{"stop": 80, "resume": 75}\n',
            )
            self.assertFalse((dest_state / "studio-key").exists())
            self.assertFalse((dest_state / "studio-sessions.json").exists())
            self.assertFalse((dest_state / "supervisor.pid").exists())
            self.assertFalse((dest / "models").exists())
            self.assertFalse((dest / ".offgrid" / "studio-key").exists())
            self.assertFalse((dest / ".offgrid" / "fleet-token").exists())
            self.assertFalse((dest / ".offgrid" / "phone-tls").exists())
            if os.name == "posix":
                self.assertEqual(
                    stat.S_IMODE((dest / "config.json").stat().st_mode), 0o600
                )
                self.assertEqual(
                    stat.S_IMODE((dest / ".offgrid").stat().st_mode), 0o700
                )

    def test_hub_state_restores_to_default_folder_under_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "source"
            state = base / "hub-state"
            _make_source(root, state)
            archive = base / "backup.ogbackup"
            create_backup(root, archive, PASSWORD, state_dir=state)
            dest = base / "dest"
            summary = restore_backup(archive, dest, PASSWORD)
            default_state = dest / ".offgrid" / "termux-hub"
            self.assertEqual(summary["state_dir"], str(default_state))
            self.assertEqual(
                (default_state / "hub-mode").read_text(encoding="utf-8"),
                "chat-only\n",
            )

    def test_backup_uses_default_state_folder_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "source"
            _make_source(root, root / ".offgrid" / "termux-hub")
            archive = base / "backup.ogbackup"
            create_backup(root, archive, PASSWORD)
            manifest = inspect_backup(archive, PASSWORD)
            listed = {
                f"{item['section']}/{item['path']}" for item in manifest["files"]
            }
            self.assertIn("hub-state/hub-mode", listed)
            self.assertIn("hub-state/charge-config.json", listed)

    def test_extra_paths_include_only_paths_inside_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "source"
            state = base / "hub-state"
            _make_source(root, state)
            notes = root / "notes"
            notes.mkdir()
            (notes / "plan.md").write_text("Keep this note\n", encoding="utf-8")
            outside = base / "outside.txt"
            outside.write_text("no\n", encoding="utf-8")
            archive = base / "backup.ogbackup"
            create_backup(
                root, archive, PASSWORD, state_dir=state, extra_paths=[notes]
            )
            listed = {
                f"{item['section']}/{item['path']}"
                for item in inspect_backup(archive, PASSWORD)["files"]
            }
            self.assertIn("workspace/notes/plan.md", listed)
            with self.assertRaises(BackupError):
                create_backup(
                    root,
                    base / "bad.ogbackup",
                    PASSWORD,
                    state_dir=state,
                    extra_paths=[outside],
                )
            with self.assertRaises(BackupError):
                create_backup(
                    root,
                    base / "excluded.ogbackup",
                    PASSWORD,
                    state_dir=state,
                    extra_paths=[root / "models"],
                )

    def test_wal_mode_sqlite_database_is_snapshotted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            (root / ".offgrid").mkdir(parents=True)
            db = root / ".offgrid" / "memory.db"
            connection = sqlite3.connect(str(db))
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("CREATE TABLE t (v TEXT)")
                connection.execute("INSERT INTO t VALUES ('wal-row')")
                connection.commit()
                archive = Path(tmp) / "wal.ogbackup"
                create_backup(root, archive, PASSWORD)
            finally:
                connection.close()
            dest = Path(tmp) / "dest"
            restore_backup(archive, dest, PASSWORD)
            restored = sqlite3.connect(str(dest / ".offgrid" / "memory.db"))
            try:
                self.assertEqual(
                    restored.execute("SELECT v FROM t").fetchone()[0], "wal-row"
                )
            finally:
                restored.close()

    def test_workspace_only_backup_has_no_hub_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            root.mkdir()
            (root / "config.json").write_text('{"a": 1}\n', encoding="utf-8")
            archive = Path(tmp) / "only.ogbackup"
            with mock.patch.dict(os.environ, {"OFFGRID_HUB_STATE_DIR": ""}):
                create_backup(root, archive, PASSWORD)
            manifest = inspect_backup(archive, PASSWORD)
            self.assertEqual(
                {item["section"] for item in manifest["files"]}, {"workspace"}
            )
            dest = Path(tmp) / "dest"
            summary = restore_backup(archive, dest, PASSWORD)
            self.assertEqual(summary["hub_state_files"], 0)
            self.assertEqual(summary["state_dir"], "")
            self.assertFalse((dest / ".offgrid" / "termux-hub").exists())


@unittest.skipUnless(vault.available(), "openssl is not installed")
class FailureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "source"
        self.state = self.base / "hub-state"
        _make_source(self.root, self.state)
        self.archive = self.base / "backup.ogbackup"
        create_backup(self.root, self.archive, PASSWORD, state_dir=self.state)

    def tearDown(self):
        self._tmp.cleanup()

    def test_wrong_passphrase_fails_and_writes_nothing(self):
        dest = self.base / "dest"
        with self.assertRaises(BackupError) as caught:
            restore_backup(self.archive, dest, "wrong passphrase!!")
        self.assertIn("wrong passphrase", str(caught.exception))
        self.assertFalse(dest.exists())
        with self.assertRaises(BackupError):
            inspect_backup(self.archive, "wrong passphrase!!")

    def test_short_or_empty_passphrase_is_refused(self):
        for value in ("", "   ", "short"):
            with self.assertRaises(BackupError):
                create_backup(
                    self.root,
                    self.base / f"bad-{len(value)}.ogbackup",
                    value,
                    state_dir=self.state,
                )
        with self.assertRaises(BackupError):
            restore_backup(self.archive, self.base / "dest", "short")

    def test_tampered_backup_is_refused(self):
        data = bytearray(self.archive.read_bytes())
        data[-5] ^= 0x01
        damaged = self.base / "damaged.ogbackup"
        damaged.write_bytes(bytes(data))
        dest = self.base / "dest"
        with self.assertRaises(BackupError):
            restore_backup(damaged, dest, PASSWORD)
        self.assertFalse(dest.exists())

    def test_bad_header_and_version_are_refused(self):
        not_backup = self.base / "not.ogbackup"
        not_backup.write_bytes(b"not a backup")
        with self.assertRaises(BackupError):
            restore_backup(not_backup, self.base / "dest", PASSWORD)
        wrong_version = self.base / "version.ogbackup"
        wrong_version.write_bytes(b"OGBACKUP1\x02" + b"\x00" * 100)
        with self.assertRaises(BackupError) as caught:
            inspect_backup(wrong_version, PASSWORD)
        self.assertIn("version", str(caught.exception))

    def test_malicious_archive_members_are_rejected_before_writing(self):
        cases = {
            "traversal": [
                _member("workspace/../escape.txt", b"escape"),
                _member("manifest.json", b"{}"),
            ],
            "absolute": [
                _member("/tmp/escape.txt", b"escape"),
                _member("manifest.json", b"{}"),
            ],
            "symlink": [
                _member(
                    "workspace/link",
                    kind=tarfile.SYMTYPE,
                    linkname="/etc/passwd",
                ),
                _member("manifest.json", b"{}"),
            ],
            "hardlink": [
                _member(
                    "workspace/link",
                    kind=tarfile.LNKTYPE,
                    linkname="manifest.json",
                ),
                _member("manifest.json", b"{}"),
            ],
            "backslash": [
                _member("workspace\\..\\escape.txt", b"escape"),
                _member("manifest.json", b"{}"),
            ],
            "unknown_section": [
                _member("other/file.txt", b"data"),
                _member("manifest.json", b"{}"),
            ],
            "duplicate": [
                _member("workspace/config.json", b"one"),
                _member("workspace/config.json", b"two"),
                _member("manifest.json", b"{}"),
            ],
        }
        for name, members in cases.items():
            with self.subTest(name=name):
                bad = self.base / f"{name}.ogbackup"
                _write_raw_backup(bad, members)
                dest = self.base / f"dest-{name}"
                with self.assertRaises(BackupError):
                    restore_backup(bad, dest, PASSWORD)
                self.assertFalse(dest.exists())

    def test_missing_or_mismatched_manifest_is_refused(self):
        missing = self.base / "missing-manifest.ogbackup"
        _write_raw_backup(missing, [_member("workspace/config.json", b"{}")])
        with self.assertRaises(BackupError):
            restore_backup(missing, self.base / "dest-missing", PASSWORD)

        manifest = {
            "schema": "offgrid.phone-backup/1",
            "format": 1,
            "files": [
                {
                    "section": "workspace",
                    "path": "../escape.txt",
                    "size": 1,
                    "sha256": "0" * 64,
                }
            ],
        }
        traversal_manifest = self.base / "bad-manifest.ogbackup"
        _write_raw_backup(
            traversal_manifest,
            [
                _member("manifest.json", json.dumps(manifest).encode()),
                _member("workspace/escape.txt", b"x"),
            ],
        )
        with self.assertRaises(BackupError):
            restore_backup(traversal_manifest, self.base / "dest-manifest", PASSWORD)

        bad_hash_manifest = dict(manifest)
        bad_hash_manifest["files"] = [
            {
                "section": "workspace",
                "path": "config.json",
                "size": 1,
                "sha256": "0" * 64,
            }
        ]
        bad_hash = self.base / "bad-hash.ogbackup"
        _write_raw_backup(
            bad_hash,
            [
                _member("manifest.json", json.dumps(bad_hash_manifest).encode()),
                _member("workspace/config.json", b"x"),
            ],
        )
        with self.assertRaises(BackupError):
            restore_backup(bad_hash, self.base / "dest-hash", PASSWORD)

    def test_non_empty_destination_needs_replace_and_replace_saves_copy(self):
        dest = self.base / "dest"
        dest.mkdir()
        (dest / "config.json").write_text("OLD CONFIG\n", encoding="utf-8")
        dest_state = self.base / "dest-state"
        with self.assertRaises(BackupError) as caught:
            restore_backup(self.archive, dest, PASSWORD, state_dir=dest_state)
        self.assertIn("not empty", str(caught.exception))
        self.assertEqual(
            (dest / "config.json").read_text(encoding="utf-8"), "OLD CONFIG\n"
        )
        self.assertFalse(dest_state.exists())

        summary = restore_backup(
            self.archive, dest, PASSWORD, state_dir=dest_state, replace=True
        )
        self.assertGreaterEqual(len(summary["pre_restore_backups"]), 1)
        snapshots = [Path(item) for item in summary["pre_restore_backups"]]
        saved = [
            snapshot / "config.json"
            for snapshot in snapshots
            if (snapshot / "config.json").exists()
        ]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(encoding="utf-8"), "OLD CONFIG\n")
        self.assertEqual(
            json.loads((dest / "config.json").read_text(encoding="utf-8"))["fleet"],
            True,
        )

    def test_existing_output_needs_force(self):
        out = self.base / "existing.ogbackup"
        out.write_bytes(b"old")
        with self.assertRaises(BackupError):
            create_backup(self.root, out, PASSWORD, state_dir=self.state)
        self.assertEqual(out.read_bytes(), b"old")
        create_backup(
            self.root, out, PASSWORD, state_dir=self.state, overwrite=True
        )
        self.assertTrue(out.read_bytes().startswith(HEADER))

    def test_missing_openssl_gives_actionable_error_without_output(self):
        out = self.base / "no-openssl.ogbackup"
        with mock.patch.object(phone_backup.vault, "available", return_value=False):
            with self.assertRaises(BackupError) as caught:
                create_backup(self.root, out, PASSWORD, state_dir=self.state)
        self.assertIn("openssl", str(caught.exception).lower())
        self.assertFalse(out.exists())
        with mock.patch.object(phone_backup.vault, "available", return_value=False):
            with self.assertRaises(BackupError) as caught:
                restore_backup(self.archive, self.base / "dest", PASSWORD)
        self.assertIn("openssl", str(caught.exception).lower())

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_source_symlinks_are_skipped_and_destination_symlinks_refused(self):
        outside = self.base / "outside.txt"
        outside.write_text("outside secret\n", encoding="utf-8")
        (self.root / ".offgrid" / "linked.json").symlink_to(outside)
        (self.root / ".offgrid" / "guides" / "linked.md").symlink_to(outside)
        archive = self.base / "symlink-source.ogbackup"
        create_backup(self.root, archive, PASSWORD, state_dir=self.state)
        listed = {
            f"{item['section']}/{item['path']}"
            for item in inspect_backup(archive, PASSWORD)["files"]
        }
        self.assertNotIn("workspace/.offgrid/linked.json", listed)
        self.assertNotIn("workspace/.offgrid/guides/linked.md", listed)
        self.assertNotIn(b"outside secret", archive.read_bytes())

        dest = self.base / "dest-link"
        dest.mkdir()
        (dest / "config.json").symlink_to(outside)
        with self.assertRaises(BackupError):
            restore_backup(
                archive, dest, PASSWORD, state_dir=self.base / "state-link", replace=True
            )
        self.assertEqual(outside.read_text(encoding="utf-8"), "outside secret\n")

        dest2 = self.base / "dest-parent-link"
        dest2.mkdir()
        (dest2 / ".offgrid").symlink_to(self.base)
        with self.assertRaises(BackupError):
            restore_backup(
                archive, dest2, PASSWORD, state_dir=self.base / "state-link2", replace=True
            )


class SelectionLimitTests(unittest.TestCase):
    def test_large_core_file_is_refused_and_optional_large_file_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            offgrid = root / ".offgrid"
            offgrid.mkdir(parents=True)
            (root / "config.json").write_text("{}", encoding="utf-8")
            (offgrid / "notes.txt").write_text("small", encoding="utf-8")
            with mock.patch.object(phone_backup, "MAX_FILE_BYTES", 64):
                # The optional note is skipped once it exceeds the limit.
                (offgrid / "notes.txt").write_text("x" * 200, encoding="utf-8")
                entries = {}
                total = [0]
                phone_backup._collect_workspace(root, entries, total)
                self.assertNotIn("workspace/.offgrid/notes.txt", entries)
                self.assertIn("workspace/config.json", entries)
                # A core state file over the limit is a clear error.
                (offgrid / "studio-chats.json").write_text("x" * 200, encoding="utf-8")
                with self.assertRaises(BackupError):
                    phone_backup._collect_workspace(root, {}, [0])


@unittest.skipUnless(vault.available(), "openssl is not installed")
class CommandLineTests(unittest.TestCase):
    def _run(self, args, env):
        # An empty pipe makes stdin clearly non-interactive on every platform.
        # The Windows NUL device can still report itself as a terminal.
        return subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "termux_backup.py"), *args],
            cwd=str(REPO_ROOT),
            env=env,
            input="",
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_cli_round_trip_uses_env_passphrase_and_never_prints_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "source"
            state = base / "hub-state"
            _make_source(root, state)
            archive = base / "cli.ogbackup"
            dest = base / "dest"
            dest_state = base / "dest-state"
            env = os.environ.copy()
            env["OFFGRID_BACKUP_PASSWORD"] = PASSWORD

            backed_up = self._run(
                [
                    "backup",
                    "--root",
                    str(root),
                    "--state-dir",
                    str(state),
                    "--out",
                    str(archive),
                    "--json",
                ],
                env,
            )
            self.assertEqual(backed_up.returncode, 0, backed_up.stderr)
            self.assertNotIn(PASSWORD, backed_up.stdout + backed_up.stderr)
            payload = json.loads(backed_up.stdout)
            self.assertEqual(Path(payload["backup"]), archive)
            self.assertGreater(payload["bytes"], 0)

            listed = self._run(["list", str(archive), "--json"], env)
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertNotIn(PASSWORD, listed.stdout + listed.stderr)
            self.assertEqual(json.loads(listed.stdout)["schema"], "offgrid.phone-backup/1")

            restored = self._run(
                [
                    "restore",
                    str(archive),
                    "--root",
                    str(dest),
                    "--state-dir",
                    str(dest_state),
                    "--json",
                ],
                env,
            )
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertNotIn(PASSWORD, restored.stdout + restored.stderr)
            summary = json.loads(restored.stdout)
            self.assertEqual(summary["files"], 12)
            self.assertEqual(
                (dest_state / "fleet-mode").read_text(encoding="utf-8"), "fleet\n"
            )

    def test_cli_non_interactive_missing_passphrase_has_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            root.mkdir()
            (root / "config.json").write_text("{}", encoding="utf-8")
            env = os.environ.copy()
            env.pop("OFFGRID_BACKUP_PASSWORD", None)
            result = self._run(
                ["backup", "--root", str(root), "--out", str(base / "out.ogbackup")],
                env,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("OFFGRID_BACKUP_PASSWORD", result.stderr)
            self.assertFalse((base / "out.ogbackup").exists())

    def test_cli_tampered_backup_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            root.mkdir()
            (root / "config.json").write_text("{}", encoding="utf-8")
            archive = base / "out.ogbackup"
            env = os.environ.copy()
            env["OFFGRID_BACKUP_PASSWORD"] = PASSWORD
            created = self._run(
                ["backup", "--root", str(root), "--out", str(archive)], env
            )
            self.assertEqual(created.returncode, 0, created.stderr)
            data = bytearray(archive.read_bytes())
            data[-1] ^= 0x01
            archive.write_bytes(bytes(data))
            result = self._run(
                ["restore", str(archive), "--root", str(base / "dest")], env
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("OffGrid backup:", result.stderr)
            self.assertFalse((base / "dest").exists())


if __name__ == "__main__":
    unittest.main()
