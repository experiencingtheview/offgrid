import hashlib
import io
import json
import os
import shutil
import stat
import struct
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from offgrid import command_backup
from offgrid.command_backup import (
    FORMAT_VERSION,
    HEADER_SIZE,
    MAGIC,
    TAG_LEN,
    BackupError,
    cleanup_drill_folders,
    create_backup,
    inspect_backup,
    preview_restore,
    restore_backup,
    restore_drill,
)

PASSWORD = "correct horse battery staple"
PRIVATE_PROFILE = "PRIVATE-PROFILE-12345"
PRIVATE_LEARNING = "PRIVATE-LEARNING-67890"
PRIVATE_GUIDE = "PRIVATE-GUIDE-12345"
PRIVATE_PROJECT = "PRIVATE-PROJECT-12345"
PRIVATE_NOTE = "PRIVATE-NOTE-12345"
PRIVATE_MANUAL = "PRIVATE-MANUAL-12345"
PRIVATE_OUTSIDE = "PRIVATE-OUTSIDE-SECRET-99999"
PRIVATE_SECRETS = (
    "SECRET-HUB-ACCESS",
    "SECRET-STUDIO-KEY",
    "SECRET-FLEET-TOKEN",
    "SECRET-TLS-KEY",
    "SECRET-PHONE-KEY",
    "SECRET-SESSION",
    "SECRET-PROJECT-ENV",
    "SECRET-PROJECT-KEY",
    "SECRET-GGUF",
    "SECRET-UNKNOWN-STATE",
    "SECRET-COLLECTION",
)
PROFILE_TEXT = json.dumps({"ram": 8, "marker": PRIVATE_PROFILE}) + "\n"
LEARNING_TEXT = json.dumps({"xp": 10, "marker": PRIVATE_LEARNING}) + "\n"
EXPECTED_FILES = {
    ("state", "profile.json"): PROFILE_TEXT,
    ("state", "learning.json"): LEARNING_TEXT,
    ("state", "security-events.json"): '{"events": []}\n',
    ("state", "drones.json"): '{"drones": []}\n',
    ("state", "drone-log.jsonl"): '{"event": "sim"}\n',
    ("state", "model-proof.json"): '{"model": "0.5b", "ok": true}\n',
    ("state", "field-mode.json"): '{"saved": true}\n',
    ("guides", "solar.md"): PRIVATE_GUIDE,
    ("guides", "solar.md.progress.json"): '{"checks": [1]}\n',
    ("projects", "app/main.py"): f"print({PRIVATE_PROJECT!r})\n",
    ("projects", "app/README.md"): "# App\n",
    ("library", "notes/field-notes.md"): f"# Notes\n{PRIVATE_NOTE}\n",
    ("library", "manuals/water-manual.txt"): f"Manual text {PRIVATE_MANUAL}\n",
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_source(root: Path, base: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    state = root / ".offgrid" / "command-center"
    state.mkdir(parents=True, exist_ok=True)
    for (section, rel), text in EXPECTED_FILES.items():
        if section == "state":
            path = state / rel
        elif section == "guides":
            path = root / ".offgrid" / "guides" / rel
        elif section == "projects":
            path = root / "projects" / rel
        else:
            path = root / "offgrid-library" / rel
        _write(path, text)

    # Excluded Command Center files: logs, unknown files, nested models, secrets.
    _write(state / "llama.log", "llama log line\n")
    _write(state / "unknown-state.txt", "SECRET-UNKNOWN-STATE\n")
    _write(state / "access-token.json", '{"token": "SECRET-UNKNOWN-STATE"}\n')
    _write(state / "models" / "big.gguf", "SECRET-GGUF\n")
    (root / ".offgrid" / "hub-access.json").write_text(
        '{"token": "SECRET-HUB-ACCESS"}\n', encoding="utf-8"
    )
    (root / ".offgrid" / "studio-key").write_text("SECRET-STUDIO-KEY\n", encoding="utf-8")
    (root / ".offgrid" / "fleet-token").write_text(
        "SECRET-FLEET-TOKEN\n", encoding="utf-8"
    )
    (root / ".offgrid" / "wall-lock.json").write_text(
        '{"pin_hash": "SECRET-SESSION"}\n', encoding="utf-8"
    )
    _write(root / ".offgrid" / "studio-sessions.json", '{"cookies": "SECRET-SESSION"}\n')
    for folder in ("studio-tls", "phone-tls"):
        _write(root / ".offgrid" / folder / "private.key", "SECRET-TLS-KEY\n")
        _write(root / ".offgrid" / folder / "cert.pem", "SECRET-PHONE-KEY\n")
    _write(root / "models" / "big.gguf", "SECRET-GGUF\n")
    _write(root / "runtime" / "llama" / "llama-server", "SECRET-TLS-KEY\n")
    _write(root / ".downloads" / "archive.zip", "SECRET-GGUF\n")

    # Excluded project and library files.
    _write(root / "projects" / "app" / ".env", "SECRET-PROJECT-ENV\n")
    _write(root / "projects" / "app" / "server.key", "SECRET-PROJECT-KEY\n")
    _write(root / "projects" / "app" / "__pycache__" / "main.pyc", "cache\n")
    _write(root / "projects" / "app" / ".hidden" / "x.py", "hidden\n")
    _write(root / "projects" / "big.bin", "SECRET-GGUF\n")
    _write(root / "projects" / "archive.zip", "SECRET-GGUF\n")
    _write(root / "offgrid-library" / "collections" / "big.txt", "SECRET-COLLECTION\n")
    _write(root / "offgrid-library" / "notes" / "credentials.json", "SECRET-SESSION\n")
    _write(root / "offgrid-library" / "manuals" / ".hidden.txt", "hidden\n")

    if os.name == "posix":
        outside = base / "outside-secret.txt"
        outside.write_text(PRIVATE_OUTSIDE + "\n", encoding="utf-8")
        for link in (
            root / "projects" / "app" / "link.txt",
            root / "offgrid-library" / "notes" / "link.md",
            root / ".offgrid" / "guides" / "link.md",
        ):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(outside)


def _member(name, data=b"", *, kind=tarfile.REGTYPE, linkname=""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = linkname
    info.mode = 0o600
    info.size = len(data) if kind == tarfile.REGTYPE else 0
    return {"info": info, "data": data}


def _tar_bytes(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for member in members:
            info = member["info"]
            if info.isfile():
                archive.addfile(info, io.BytesIO(member.get("data", b"")))
            else:
                archive.addfile(info)
    return buffer.getvalue()


def _sealed_raw_archive(path: Path, members, password=PASSWORD) -> None:
    payload = _tar_bytes(members)
    path.write_bytes(command_backup._seal_payload(payload, password))


def _manifest_for(entries):
    files = []
    for section, rel, data in entries:
        files.append(
            {
                "section": section,
                "path": rel,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return {
        "schema": command_backup.SCHEMA,
        "format": FORMAT_VERSION,
        "created_at": "2026-01-01T00:00:00Z",
        "files": files,
    }


class EncryptionVectorTests(unittest.TestCase):
    def test_chacha20_matches_rfc_8439_vector(self):
        key = bytes(range(32))
        nonce = bytes.fromhex("000000000000004a00000000")
        plaintext = (
            b"Ladies and Gentlemen of the class of '99: If I could offer you only "
            b"one tip for the future, sunscreen would be it."
        )
        expected = bytes.fromhex(
            "6e2e359a2568f98041ba0728dd0d6981"
            "e97e7aec1d4360c20a27afccfd9fae0b"
            "f91b65c5524733ab8f593dabcd62b357"
            "1639d624e65152ab8f530c359f0861d8"
            "07ca0dbf500d6a6156a38e088a22b65e"
            "52bc514d16ccf806818ce91ab7793736"
            "5af90bbf74a35be6b40b8eedf2785e42"
            "874d"
        )
        ciphertext = command_backup._chacha20_xor(key, nonce, plaintext)
        self.assertEqual(ciphertext, expected)
        self.assertEqual(
            command_backup._chacha20_xor(key, nonce, ciphertext), plaintext
        )


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "source"
        _make_source(self.root, self.base)
        self.archive = self.base / "command-backup.ogcb"
        create_backup(self.root, self.archive, PASSWORD)

    def tearDown(self):
        self._tmp.cleanup()

    def test_backup_is_encrypted_versioned_and_has_no_secrets(self):
        raw = self.archive.read_bytes()
        self.assertTrue(raw.startswith(MAGIC))
        magic, version, kdf_id, cipher_id, mac_id, iterations, salt, nonce = (
            command_backup._HEADER.unpack(raw[:HEADER_SIZE])
        )
        self.assertEqual(magic, MAGIC)
        self.assertEqual(version, FORMAT_VERSION)
        self.assertEqual((kdf_id, cipher_id, mac_id), (1, 1, 1))
        self.assertEqual(iterations, command_backup.PBKDF2_ITERATIONS)
        self.assertEqual(len(salt), 16)
        self.assertEqual(len(nonce), 12)
        self.assertGreaterEqual(len(raw), HEADER_SIZE + TAG_LEN)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.archive.stat().st_mode), 0o600)
        text = raw.decode("latin-1")
        for secret in (
            PRIVATE_PROFILE,
            PRIVATE_LEARNING,
            PRIVATE_GUIDE,
            PRIVATE_PROJECT,
            PRIVATE_NOTE,
            PRIVATE_MANUAL,
            PRIVATE_OUTSIDE,
            PASSWORD,
            *PRIVATE_SECRETS,
        ):
            self.assertNotIn(secret, text)

        metadata = inspect_backup(self.archive, PASSWORD)
        self.assertNotIn(PASSWORD, json.dumps(metadata))
        self.assertEqual(metadata["schema"], command_backup.SCHEMA)
        self.assertEqual(metadata["file_count"], len(EXPECTED_FILES))
        expected_total = 0
        for section, rel in EXPECTED_FILES:
            if section == "state":
                source_path = self.root / ".offgrid" / "command-center" / rel
            elif section == "guides":
                source_path = self.root / ".offgrid" / "guides" / rel
            elif section == "projects":
                source_path = self.root / "projects" / rel
            else:
                source_path = self.root / "offgrid-library" / rel
            expected_total += len(source_path.read_bytes())
        self.assertEqual(metadata["total_bytes"], expected_total)
        self.assertEqual(
            metadata["sections"],
            {"state": 7, "guides": 2, "projects": 2, "library": 2},
        )
        listed = {
            (item["section"], item["path"]) for item in metadata["files"]
        }
        self.assertEqual(listed, set(EXPECTED_FILES))
        all_paths = " ".join(
            f"{item['section']}/{item['path']}" for item in metadata["files"]
        )
        for forbidden in (
            "hub-access",
            "studio-key",
            "fleet-token",
            "wall-lock",
            "studio-tls",
            "phone-tls",
            "llama.log",
            "unknown-state",
            "access-token",
            ".env",
            "server.key",
            ".gguf",
            "collections/",
            "credentials.json",
            "link.txt",
            "link.md",
        ):
            self.assertNotIn(forbidden, all_paths, forbidden)

    def test_preview_and_restore_roundtrip(self):
        dest = self.base / "new-workspace"
        preview = preview_restore(self.archive, dest, PASSWORD)
        self.assertFalse(dest.exists())
        self.assertEqual(preview["files"], len(EXPECTED_FILES))
        self.assertEqual(preview["conflicts"], [])
        self.assertTrue(preview["can_restore"])
        self.assertFalse(preview["needs_replace"])
        self.assertEqual(
            preview["sections"],
            {"state": 7, "guides": 2, "projects": 2, "library": 2},
        )
        self.assertEqual(len(preview["entries"]), len(EXPECTED_FILES))

        summary = restore_backup(self.archive, dest, PASSWORD)
        self.assertEqual(summary["files"], len(EXPECTED_FILES))
        self.assertEqual(summary["state_files"], 7)
        self.assertEqual(summary["guide_files"], 2)
        self.assertEqual(summary["project_files"], 2)
        self.assertEqual(summary["library_files"], 2)
        self.assertEqual(
            summary["sections"],
            {"state": 7, "guides": 2, "projects": 2, "library": 2},
        )
        self.assertEqual(summary["total_bytes"], preview["total_bytes"])
        self.assertEqual(summary["workspace"], str(dest))
        self.assertEqual(summary["library"], "offgrid-library")

        for (section, rel), text in EXPECTED_FILES.items():
            if section == "state":
                path = dest / ".offgrid" / "command-center" / rel
            elif section == "guides":
                path = dest / ".offgrid" / "guides" / rel
            elif section == "projects":
                path = dest / "projects" / rel
            else:
                path = dest / "offgrid-library" / rel
            self.assertTrue(path.is_file(), path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        # Excluded files stay out of the restored workspace.
        for rel in (
            ".offgrid/hub-access.json",
            ".offgrid/studio-key",
            ".offgrid/fleet-token",
            ".offgrid/wall-lock.json",
            ".offgrid/studio-sessions.json",
            ".offgrid/studio-tls",
            ".offgrid/phone-tls",
            ".offgrid/command-center/llama.log",
            "models",
            "runtime",
            ".downloads",
            "projects/app/.env",
            "projects/app/server.key",
            "projects/big.bin",
            "offgrid-library/collections",
            "offgrid-library/notes/credentials.json",
        ):
            self.assertFalse((dest / rel).exists(), rel)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o700)
            self.assertFalse((dest / "projects" / "app" / "link.txt").exists())
            self.assertFalse(
                (dest / "offgrid-library" / "notes" / "link.md").exists()
            )

    def test_two_backups_use_fresh_salt_and_nonce(self):
        second = self.base / "second.ogcb"
        create_backup(self.root, second, PASSWORD)
        first_raw = self.archive.read_bytes()
        second_raw = second.read_bytes()
        first_fields = command_backup._HEADER.unpack(first_raw[:HEADER_SIZE])
        second_fields = command_backup._HEADER.unpack(second_raw[:HEADER_SIZE])
        self.assertNotEqual(first_fields[6], second_fields[6])  # salt
        self.assertNotEqual(first_fields[7], second_fields[7])  # nonce
        self.assertNotEqual(first_raw[HEADER_SIZE:-TAG_LEN], second_raw[HEADER_SIZE:-TAG_LEN])
        self.assertEqual(inspect_backup(second, PASSWORD)["file_count"], len(EXPECTED_FILES))

    def test_output_inside_projects_is_not_included(self):
        nested = self.root / "projects" / "backup.ogcb"
        create_backup(self.root, nested, "another passphrase")
        listed = {
            (item["section"], item["path"])
            for item in inspect_backup(nested, "another passphrase")["files"]
        }
        self.assertEqual(listed, set(EXPECTED_FILES))
        create_backup(self.root, nested, "another passphrase", overwrite=True)
        listed_again = {
            (item["section"], item["path"])
            for item in inspect_backup(nested, "another passphrase")["files"]
        }
        self.assertEqual(listed_again, set(EXPECTED_FILES))

    def test_custom_library_setting_is_used_for_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            _write(
                root / ".offgrid" / "command-center" / "profile.json",
                '{"ram": 4}\n',
            )
            _write(root / "custom-library" / "notes" / "n.md", "custom note\n")
            archive = base / "custom.ogcb"
            with mock.patch.dict(os.environ, {"OFFGRID_LIBRARY": "custom-library"}):
                create_backup(root, archive, PASSWORD)
                metadata = inspect_backup(archive, PASSWORD)
                listed = {
                    (item["section"], item["path"]) for item in metadata["files"]
                }
                self.assertEqual(
                    listed,
                    {
                        ("state", "profile.json"),
                        ("library", "notes/n.md"),
                    },
                )
                dest = base / "dest"
                restore_backup(archive, dest, PASSWORD)
            self.assertEqual(
                (dest / "custom-library" / "notes" / "n.md").read_text(
                    encoding="utf-8"
                ),
                "custom note\n",
            )


class LimitsAndSettingsTests(unittest.TestCase):
    def test_passphrase_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            _write(root / ".offgrid" / "command-center" / "profile.json", "{}\n")
            for value in ("", "   ", "short", "x" * 1025):
                with self.subTest(length=len(value)):
                    with self.assertRaises(BackupError):
                        create_backup(root, base / "bad.ogcb", value)
            archive = base / "good.ogcb"
            create_backup(root, archive, "a-unicode-passphrase-\u00e9")
            inspect_backup(archive, "a-unicode-passphrase-\u00e9")
            for value in ("", "short"):
                with self.assertRaises(BackupError):
                    inspect_backup(archive, value)
                with self.assertRaises(BackupError):
                    restore_backup(archive, base / "dest", value)
            self.assertFalse((base / "dest").exists())

    def test_missing_root_and_empty_state_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with self.assertRaises(BackupError):
                create_backup(base / "missing", base / "out.ogcb", PASSWORD)
            empty = base / "empty"
            empty.mkdir()
            _write(empty / "README.md", "nothing to back up\n")
            _write(empty / ".offgrid" / "hub-access.json", "secret\n")
            with self.assertRaises(BackupError) as caught:
                create_backup(empty, base / "out.ogcb", PASSWORD)
            self.assertIn("no Command Center state", str(caught.exception))
            self.assertFalse((base / "out.ogcb").exists())

    def test_existing_output_needs_overwrite_and_output_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            _write(root / ".offgrid" / "command-center" / "profile.json", "{}\n")
            out = base / "out.ogcb"
            out.write_bytes(b"old")
            with self.assertRaises(BackupError):
                create_backup(root, out, PASSWORD)
            self.assertEqual(out.read_bytes(), b"old")
            create_backup(root, out, PASSWORD, overwrite=True)
            self.assertTrue(out.read_bytes().startswith(MAGIC))
            folder = base / "folder"
            folder.mkdir()
            with self.assertRaises(BackupError):
                create_backup(root, folder, PASSWORD)
            if os.name == "posix":
                target = base / "real.ogcb"
                target.write_bytes(b"old")
                link = base / "link.ogcb"
                link.symlink_to(target)
                with self.assertRaises(BackupError):
                    create_backup(root, link, PASSWORD, overwrite=True)
                self.assertEqual(target.read_bytes(), b"old")

    def test_size_limits_bound_state_and_skip_large_optional_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            _write(root / ".offgrid" / "command-center" / "profile.json", "x" * 200)
            _write(root / "projects" / "huge.txt", "p" * 200)
            _write(root / "projects" / "small.txt", "ok")
            with self.assertRaises(BackupError):
                with mock.patch.object(command_backup, "MAX_FILE_BYTES", 64):
                    create_backup(root, base / "too-big.ogcb", PASSWORD)
            _write(root / ".offgrid" / "command-center" / "profile.json", "{}")
            archive = base / "bounded.ogcb"
            with mock.patch.object(command_backup, "MAX_FILE_BYTES", 64):
                create_backup(root, archive, PASSWORD)
            listed = {
                (item["section"], item["path"])
                for item in inspect_backup(archive, PASSWORD)["files"]
            }
            self.assertEqual(
                listed,
                {("state", "profile.json"), ("projects", "small.txt")},
            )


class FailureTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "source"
        _make_source(self.root, self.base)
        self.archive = self.base / "backup.ogcb"
        create_backup(self.root, self.archive, PASSWORD)

    def tearDown(self):
        self._tmp.cleanup()

    def test_wrong_passphrase_refused_and_writes_nothing(self):
        dest = self.base / "dest"
        for action, args in (
            (inspect_backup, (self.archive, "wrong passphrase!!")),
            (preview_restore, (self.archive, dest, "wrong passphrase!!")),
            (restore_backup, (self.archive, dest, "wrong passphrase!!")),
        ):
            with self.subTest(action=action.__name__):
                with self.assertRaises(BackupError) as caught:
                    action(*args)
                self.assertIn("wrong passphrase", str(caught.exception))
        self.assertFalse(dest.exists())

    def test_tamper_truncation_and_bad_header_are_refused(self):
        original = self.archive.read_bytes()
        cases = {}
        tag_flip = bytearray(original)
        tag_flip[-1] ^= 0x01
        cases["tag"] = bytes(tag_flip)
        cipher_flip = bytearray(original)
        cipher_flip[HEADER_SIZE + 10] ^= 0x01
        cases["ciphertext"] = bytes(cipher_flip)
        salt_flip = bytearray(original)
        salt_flip[16] ^= 0x01
        cases["header"] = bytes(salt_flip)
        cases["truncated"] = original[:-10]
        cases["short"] = b"not a backup"
        cases["wrong_magic"] = b"NOTMAGIC" + original[8:]
        wrong_version = bytearray(original)
        wrong_version[len(MAGIC)] = 2
        cases["wrong_version"] = bytes(wrong_version)
        wrong_kdf = bytearray(original)
        wrong_kdf[len(MAGIC) + 1] = 9
        cases["wrong_kdf"] = bytes(wrong_kdf)
        for name, raw in cases.items():
            with self.subTest(name=name):
                bad = self.base / f"{name}.ogcb"
                bad.write_bytes(raw)
                dest = self.base / f"dest-{name}"
                with self.assertRaises(BackupError):
                    restore_backup(bad, dest, PASSWORD)
                self.assertFalse(dest.exists())
                with self.assertRaises(BackupError):
                    inspect_backup(bad, PASSWORD)
        wrong_version_path = self.base / "wrong_version.ogcb"
        with self.assertRaises(BackupError) as caught:
            inspect_backup(wrong_version_path, PASSWORD)
        self.assertIn("version", str(caught.exception))

    def test_malicious_archives_are_rejected_before_writing(self):
        profile = b'{"ram": 8}\n'
        valid_manifest = _manifest_for([("state", "profile.json", profile)])
        manifest_member = _member(
            "manifest.json", json.dumps(valid_manifest).encode("utf-8")
        )
        wrong_hash_manifest = _manifest_for([("state", "profile.json", b"other")])
        cases = {
            "traversal": [
                manifest_member,
                _member("projects/../escape.txt", b"escape"),
            ],
            "absolute": [
                manifest_member,
                _member("/tmp/escape.txt", b"escape"),
            ],
            "backslash": [
                manifest_member,
                _member("projects\\..\\escape.txt", b"escape"),
            ],
            "symlink": [
                manifest_member,
                _member(
                    "projects/link",
                    kind=tarfile.SYMTYPE,
                    linkname="/etc/passwd",
                ),
            ],
            "hardlink": [
                manifest_member,
                _member(
                    "projects/link",
                    kind=tarfile.LNKTYPE,
                    linkname="state/profile.json",
                ),
            ],
            "duplicate": [
                manifest_member,
                _member("state/profile.json", profile),
                _member("state/profile.json", profile),
            ],
            "unknown_section": [
                manifest_member,
                _member("other/file.txt", b"x"),
            ],
            "secret_state": [
                manifest_member,
                _member("state/hub-access.json", b"secret"),
            ],
            "library_collection": [
                manifest_member,
                _member("library/collections/big.txt", b"x"),
            ],
            "extra_file": [
                manifest_member,
                _member("state/profile.json", profile),
                _member("state/learning.json", b"{}"),
            ],
            "wrong_hash": [
                _member(
                    "manifest.json",
                    json.dumps(wrong_hash_manifest).encode("utf-8"),
                ),
                _member("state/profile.json", profile),
            ],
            "missing_manifest": [
                _member("state/profile.json", profile),
            ],
        }
        for name, members in cases.items():
            with self.subTest(name=name):
                bad = self.base / f"bad-{name}.ogcb"
                _sealed_raw_archive(bad, members)
                dest = self.base / f"dest-{name}"
                with self.assertRaises(BackupError):
                    restore_backup(bad, dest, PASSWORD)
                self.assertFalse(dest.exists())
                with self.assertRaises(BackupError):
                    inspect_backup(bad, PASSWORD)

        traversal_manifest = dict(valid_manifest)
        traversal_manifest["files"] = [
            {
                "section": "state",
                "path": "../escape.json",
                "size": 1,
                "sha256": "0" * 64,
            }
        ]
        bad = self.base / "bad-manifest-path.ogcb"
        _sealed_raw_archive(
            bad,
            [
                _member(
                    "manifest.json",
                    json.dumps(traversal_manifest).encode("utf-8"),
                ),
                _member("state/profile.json", b"x"),
            ],
        )
        with self.assertRaises(BackupError):
            restore_backup(bad, self.base / "dest-manifest-path", PASSWORD)
        self.assertFalse((self.base / "dest-manifest-path").exists())

        bad_schema = dict(valid_manifest)
        bad_schema["schema"] = "other/1"
        bad = self.base / "bad-schema.ogcb"
        _sealed_raw_archive(
            bad,
            [
                _member("manifest.json", json.dumps(bad_schema).encode("utf-8")),
                _member("state/profile.json", profile),
            ],
        )
        with self.assertRaises(BackupError):
            restore_backup(bad, self.base / "dest-schema", PASSWORD)
        self.assertFalse((self.base / "dest-schema").exists())

    def test_conflicts_need_replace_and_preview_never_writes(self):
        dest = self.base / "existing"
        old_profile = '{"old": "PROFILE"}\n'
        old_main = "print('old main')\n"
        _write(dest / ".offgrid" / "command-center" / "profile.json", old_profile)
        _write(dest / "projects" / "app" / "main.py", old_main)
        _write(dest / "unrelated.txt", "keep me\n")

        preview = preview_restore(self.archive, dest, PASSWORD)
        self.assertFalse(preview["can_restore"])
        self.assertTrue(preview["needs_replace"])
        self.assertEqual(
            set(preview["conflicts"]),
            {
                ".offgrid/command-center/profile.json",
                "projects/app/main.py",
            },
        )
        self.assertTrue(any(item["exists"] for item in preview["entries"]))
        self.assertEqual(
            (dest / ".offgrid" / "command-center" / "profile.json").read_text(
                encoding="utf-8"
            ),
            old_profile,
        )
        self.assertFalse((dest / ".offgrid" / "command-center" / "learning.json").exists())
        self.assertFalse((dest / "projects" / "app" / "README.md").exists())
        self.assertEqual(
            (dest / "unrelated.txt").read_text(encoding="utf-8"), "keep me\n"
        )

        preview_replace = preview_restore(self.archive, dest, PASSWORD, replace=True)
        self.assertTrue(preview_replace["can_restore"])
        self.assertTrue(preview_replace["needs_replace"])
        self.assertEqual(set(preview_replace["conflicts"]), set(preview["conflicts"]))
        self.assertFalse((dest / ".offgrid" / "command-center" / "learning.json").exists())

        with self.assertRaises(BackupError) as caught:
            restore_backup(self.archive, dest, PASSWORD)
        self.assertIn("replace", str(caught.exception))
        self.assertEqual(
            (dest / ".offgrid" / "command-center" / "profile.json").read_text(
                encoding="utf-8"
            ),
            old_profile,
        )
        self.assertEqual(
            (dest / "projects" / "app" / "main.py").read_text(encoding="utf-8"),
            old_main,
        )
        self.assertFalse((dest / ".offgrid" / "command-center" / "learning.json").exists())

        summary = restore_backup(self.archive, dest, PASSWORD, replace=True)
        self.assertEqual(summary["files"], len(EXPECTED_FILES))
        self.assertEqual(summary["replaced"], 2)
        self.assertEqual(
            (dest / ".offgrid" / "command-center" / "profile.json").read_text(
                encoding="utf-8"
            ),
            PROFILE_TEXT,
        )
        self.assertEqual(
            (dest / "projects" / "app" / "main.py").read_text(encoding="utf-8"),
            EXPECTED_FILES[("projects", "app/main.py")],
        )
        self.assertEqual(
            (dest / "unrelated.txt").read_text(encoding="utf-8"), "keep me\n"
        )
        self.assertTrue((dest / "offgrid-library" / "notes" / "field-notes.md").is_file())

    def test_restore_rolls_back_on_write_failure(self):
        dest = self.base / "rollback"
        old_profile = '{"old": "PROFILE"}\n'
        old_guide = "OLD GUIDE\n"
        old_main = "OLD MAIN\n"
        _write(dest / ".offgrid" / "command-center" / "profile.json", old_profile)
        _write(dest / ".offgrid" / "guides" / "solar.md", old_guide)
        _write(dest / "projects" / "app" / "main.py", old_main)
        _write(dest / "unrelated.txt", "keep me\n")
        original = command_backup._atomic_install
        seen = []

        def flaky(target, data):
            seen.append(Path(target))
            if Path(target).name == "water-manual.txt":
                raise BackupError("injected write failure")
            return original(target, data)

        with mock.patch.object(command_backup, "_atomic_install", side_effect=flaky):
            with self.assertRaises(BackupError) as caught:
                restore_backup(self.archive, dest, PASSWORD, replace=True)
        self.assertIn("injected write failure", str(caught.exception))
        self.assertTrue(any(path.name == "water-manual.txt" for path in seen))
        self.assertEqual(
            (dest / ".offgrid" / "command-center" / "profile.json").read_text(
                encoding="utf-8"
            ),
            old_profile,
        )
        self.assertEqual(
            (dest / ".offgrid" / "guides" / "solar.md").read_text(encoding="utf-8"),
            old_guide,
        )
        self.assertEqual(
            (dest / "projects" / "app" / "main.py").read_text(encoding="utf-8"),
            old_main,
        )
        self.assertEqual(
            (dest / "unrelated.txt").read_text(encoding="utf-8"), "keep me\n"
        )
        for absent in (
            ".offgrid/command-center/learning.json",
            ".offgrid/command-center/security-events.json",
            ".offgrid/guides/solar.md.progress.json",
            "projects/app/README.md",
            "offgrid-library",
        ):
            self.assertFalse((dest / absent).exists(), absent)
        self.assertEqual(list(dest.rglob("*.tmp")), [])

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_destination_symlinks_are_refused(self):
        outside = self.base / "outside-destination.txt"
        outside.write_text("outside stays\n", encoding="utf-8")
        dest_link = self.base / "dest-link"
        dest_link.symlink_to(self.base)
        with self.assertRaises(BackupError):
            restore_backup(self.archive, dest_link, PASSWORD)
        dest = self.base / "dest-state-link"
        dest.mkdir()
        (dest / ".offgrid").mkdir()
        (dest / ".offgrid" / "command-center").symlink_to(self.base)
        with self.assertRaises(BackupError):
            restore_backup(self.archive, dest, PASSWORD, replace=True)
        self.assertFalse((self.base / "profile.json").exists())
        self.assertEqual(outside.read_text(encoding="utf-8"), "outside stays\n")
        self.assertFalse((dest / "projects").exists())

        dest2 = self.base / "dest-parent-link"
        dest2.mkdir()
        (dest2 / ".offgrid").symlink_to(self.base)
        with self.assertRaises(BackupError):
            restore_backup(self.archive, dest2, PASSWORD, replace=True)
        self.assertFalse((self.base / "command-center").exists())


class RestoreDrillTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "source"
        _make_source(self.root, self.base)
        self.archive = self.base / "command-backup.ogcb"
        create_backup(self.root, self.archive, PASSWORD)

    def tearDown(self):
        self._tmp.cleanup()

    def _snapshot(self, root: Path):
        rows = []
        for current, dirnames, filenames in os.walk(str(root), followlinks=False):
            dirnames.sort()
            current_path = Path(current)
            for name in sorted(filenames):
                path = current_path / name
                rel = path.relative_to(root).as_posix()
                if path.is_symlink():
                    rows.append((rel, "link", os.readlink(path)))
                else:
                    rows.append((rel, "file", path.read_bytes()))
        return rows

    def _record_drill_path(self):
        original = tempfile.mkdtemp
        created = []

        def wrapped(*args, **kwargs):
            result = original(*args, **kwargs)
            created.append(Path(result))
            return result

        return created, mock.patch.object(
            command_backup.tempfile, "mkdtemp", side_effect=wrapped
        )

    def test_success_cleans_temp_and_leaves_real_workspace_untouched(self):
        before = self._snapshot(self.root)
        created, patcher = self._record_drill_path()
        with patcher:
            report = restore_drill(
                self.archive,
                PASSWORD,
                workspace_root=self.root,
            )
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["files"], len(EXPECTED_FILES))
        self.assertEqual(
            report["sections"],
            {"state": 7, "guides": 2, "projects": 2, "library": 2},
        )
        for name, item in report["checks"].items():
            self.assertTrue(item["ok"], name)
        self.assertFalse(report["kept"])
        self.assertNotIn("temp_dir", report)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists())
        self.assertEqual(self._snapshot(self.root), before)
        text = json.dumps(report)
        self.assertNotIn(PASSWORD, text)
        for secret in (
            PRIVATE_PROFILE,
            PRIVATE_LEARNING,
            PRIVATE_GUIDE,
            PRIVATE_PROJECT,
            PRIVATE_NOTE,
            PRIVATE_MANUAL,
            *PRIVATE_SECRETS,
        ):
            self.assertNotIn(secret, text)

    def test_keep_preserves_temp_with_restored_files_and_exclusions(self):
        before = self._snapshot(self.root)
        report = restore_drill(self.archive, PASSWORD, keep=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["kept"])
        self.assertIn("temp_dir", report)
        temp_dir = Path(report["temp_dir"])
        try:
            self.assertTrue(temp_dir.is_dir())
            for (section, rel), text in EXPECTED_FILES.items():
                if section == "state":
                    path = temp_dir / ".offgrid" / "command-center" / rel
                elif section == "guides":
                    path = temp_dir / ".offgrid" / "guides" / rel
                elif section == "projects":
                    path = temp_dir / "projects" / rel
                else:
                    path = temp_dir / "offgrid-library" / rel
                self.assertEqual(path.read_text(encoding="utf-8"), text)
            for absent in (
                ".offgrid/hub-access.json",
                ".offgrid/studio-key",
                "projects/app/.env",
                "projects/app/server.key",
                "models",
                "runtime",
                "offgrid-library/collections",
            ):
                self.assertFalse((temp_dir / absent).exists(), absent)
            self.assertTrue(report["checks"]["cleanup"]["ok"])
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        self.assertFalse(temp_dir.exists())
        self.assertEqual(self._snapshot(self.root), before)

    def test_wrong_passphrase_missing_and_damaged_archive_return_failure(self):
        created, patcher = self._record_drill_path()
        with patcher:
            wrong = restore_drill(self.archive, "wrong passphrase!!")
        self.assertFalse(wrong["ok"])
        self.assertFalse(wrong["checks"]["decrypt"]["ok"])
        self.assertTrue(wrong["errors"])
        self.assertNotIn("temp_dir", wrong)
        self.assertFalse(wrong["kept"])
        self.assertTrue(wrong["checks"]["cleanup"]["ok"])
        self.assertEqual(created, [])
        self.assertNotIn("wrong passphrase!!", json.dumps(wrong))

        missing = restore_drill(self.base / "missing.ogcb", PASSWORD)
        self.assertFalse(missing["ok"])
        self.assertFalse(missing["checks"]["decrypt"]["ok"])
        self.assertTrue(missing["errors"])
        self.assertEqual(created, [])

        damaged = self.base / "damaged.ogcb"
        raw = bytearray(self.archive.read_bytes())
        raw[-1] ^= 0x01
        damaged.write_bytes(bytes(raw))
        corrupt = restore_drill(damaged, PASSWORD)
        self.assertFalse(corrupt["ok"])
        self.assertFalse(corrupt["checks"]["decrypt"]["ok"])
        self.assertTrue(corrupt["errors"])
        self.assertEqual(created, [])

    def test_bad_manifest_fails_after_decrypt_without_creating_temp(self):
        bad = self.base / "bad-manifest.ogcb"
        _sealed_raw_archive(
            bad,
            [_member("state/profile.json", b"{}")],
        )
        created, patcher = self._record_drill_path()
        with patcher:
            report = restore_drill(bad, PASSWORD)
        self.assertFalse(report["ok"])
        self.assertTrue(report["checks"]["decrypt"]["ok"])
        self.assertFalse(report["checks"]["manifest"]["ok"])
        self.assertTrue(report["errors"])
        self.assertEqual(created, [])
        self.assertTrue(report["checks"]["cleanup"]["ok"])

    def test_tampered_restored_file_fails_hash_check_and_cleans_up(self):
        original = command_backup.restore_backup
        created, patcher = self._record_drill_path()

        def tampering(archive, destination_root, passphrase, **kwargs):
            result = original(archive, destination_root, passphrase, **kwargs)
            target = (
                Path(destination_root)
                / ".offgrid"
                / "command-center"
                / "profile.json"
            )
            target.write_bytes(b"X" * len(target.read_bytes()))
            return result

        with patcher, mock.patch.object(
            command_backup, "restore_backup", side_effect=tampering
        ):
            report = restore_drill(self.archive, PASSWORD)
        self.assertFalse(report["ok"])
        self.assertTrue(report["checks"]["restore"]["ok"])
        self.assertFalse(report["checks"]["hashes"]["ok"])
        self.assertIn("SHA-256 mismatch", report["checks"]["hashes"]["detail"])
        self.assertTrue(report["checks"]["cleanup"]["ok"])
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists())
        self.assertNotIn(PASSWORD, json.dumps(report))

    def test_secret_and_unexpected_restored_files_are_flagged(self):
        original = command_backup.restore_backup

        def adding(archive, destination_root, passphrase, **kwargs):
            result = original(archive, destination_root, passphrase, **kwargs)
            extra = Path(destination_root) / "projects" / "app" / "credentials.json"
            extra.write_text('{"token": "SECRET"}\n', encoding="utf-8")
            return result

        with mock.patch.object(
            command_backup, "restore_backup", side_effect=adding
        ):
            report = restore_drill(self.archive, PASSWORD)
        self.assertFalse(report["ok"])
        self.assertTrue(report["checks"]["hashes"]["ok"])
        self.assertFalse(report["checks"]["no_unexpected"]["ok"])
        self.assertFalse(report["checks"]["no_secrets"]["ok"])
        self.assertIn("credentials.json", report["checks"]["no_secrets"]["detail"])
        self.assertTrue(report["checks"]["cleanup"]["ok"])
        self.assertNotIn("SECRET", json.dumps(report))

    def test_restore_failure_returns_report_and_cleans_temp(self):
        created, patcher = self._record_drill_path()
        with patcher, mock.patch.object(
            command_backup,
            "restore_backup",
            side_effect=BackupError("injected restore failure"),
        ):
            report = restore_drill(self.archive, PASSWORD)
        self.assertFalse(report["ok"])
        self.assertFalse(report["checks"]["restore"]["ok"])
        self.assertIn("injected restore failure", report["errors"])
        self.assertTrue(report["checks"]["cleanup"]["ok"])
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists())
        self.assertNotIn("temp_dir", report)

    def test_cleanup_failure_marks_report_failed_and_reports_path(self):
        created, patcher = self._record_drill_path()
        with patcher, mock.patch.object(
            command_backup.shutil,
            "rmtree",
            side_effect=OSError("injected cleanup failure"),
        ):
            report = restore_drill(self.archive, PASSWORD)
        try:
            self.assertFalse(report["ok"])
            self.assertFalse(report["checks"]["cleanup"]["ok"])
            self.assertEqual(len(created), 1)
            self.assertTrue(created[0].exists())
            self.assertIn("injected cleanup failure", report["checks"]["cleanup"]["detail"])
            self.assertIn(str(created[0]), report["checks"]["cleanup"]["detail"])
            self.assertNotIn("temp_dir", report)
        finally:
            if created:
                shutil.rmtree(created[0], ignore_errors=True)

    def test_temporary_folder_inside_workspace_is_refused(self):
        created, patcher = self._record_drill_path()
        with patcher, mock.patch.object(
            command_backup.tempfile,
            "gettempdir",
            return_value=str(self.root / "tmp"),
        ):
            report = restore_drill(
                self.archive,
                PASSWORD,
                workspace_root=self.root,
            )
        self.assertFalse(report["ok"])
        self.assertFalse(report["checks"]["cleanup"]["ok"])
        self.assertIn("inside the workspace", " ".join(report["errors"]))
        self.assertEqual(created, [])
        self.assertNotIn("temp_dir", report)

    def test_custom_library_folder_is_restored_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            _write(
                root / ".offgrid" / "command-center" / "profile.json",
                '{"ram": 4}\n',
            )
            _write(root / "custom-library" / "notes" / "n.md", "custom note\n")
            archive = base / "custom.ogcb"
            with mock.patch.dict(os.environ, {"OFFGRID_LIBRARY": "custom-library"}):
                create_backup(root, archive, PASSWORD)
                report = restore_drill(
                    archive,
                    PASSWORD,
                    library_dir="custom-library",
                )
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["sections"]["library"], 1)
            self.assertEqual(report["checks"]["hashes"]["ok"], True)


class CleanupDrillFoldersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-drill-cleanup-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.temp_root = self.base / "tmp"
        self.temp_root.mkdir()
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()

    def make_folder(self, name, age_days, payload=b"restored"):
        path = self.temp_root / name
        path.mkdir()
        (path / "restored.txt").write_bytes(payload)
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
        return path

    def test_keeps_newest_and_removes_expired_or_extra_folders(self):
        old = self.make_folder("offgrid-restore-drill-old", 20, b"o" * 11)
        newest = self.make_folder("offgrid-restore-drill-newest", 1, b"n" * 13)
        second = self.make_folder("offgrid-restore-drill-second", 2, b"s" * 17)
        extra = self.make_folder("offgrid-restore-drill-extra", 3, b"e" * 19)
        unrelated = self.temp_root / "other-folder"
        unrelated.mkdir()
        (unrelated / "keep.txt").write_text("keep", encoding="utf-8")
        stray_file = self.temp_root / "offgrid-restore-drill-file"
        stray_file.write_text("keep", encoding="utf-8")

        report = cleanup_drill_folders(
            temp_root=self.temp_root,
            max_age_days=7,
            keep=2,
            workspace_root=self.workspace,
        )

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["temp_root"], str(self.temp_root))
        self.assertEqual(report["removed"], sorted([str(old), str(extra)]))
        self.assertEqual(report["kept"], sorted([str(newest), str(second)]))
        self.assertEqual(report["freed_bytes"], 11 + 19)
        self.assertEqual(report["errors"], [])
        self.assertFalse(old.exists())
        self.assertFalse(extra.exists())
        self.assertTrue(newest.exists())
        self.assertTrue(second.exists())
        self.assertTrue(unrelated.is_dir())
        self.assertEqual((unrelated / "keep.txt").read_text(encoding="utf-8"), "keep")
        self.assertTrue(stray_file.is_file())

    def test_expired_folders_are_removed_even_within_keep(self):
        expired = self.make_folder("offgrid-restore-drill-expired", 15)
        recent = self.make_folder("offgrid-restore-drill-recent", 1)

        report = cleanup_drill_folders(
            temp_root=self.temp_root,
            max_age_days=7,
            keep=2,
            workspace_root=self.workspace,
        )

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["removed"], [str(expired)])
        self.assertEqual(report["kept"], [str(recent)])
        self.assertFalse(expired.exists())
        self.assertTrue(recent.exists())

    def test_keep_zero_removes_all_real_drill_folders(self):
        first = self.make_folder("offgrid-restore-drill-a", 1)
        second = self.make_folder("offgrid-restore-drill-b", 2)

        report = cleanup_drill_folders(
            temp_root=self.temp_root, max_age_days=7, keep=0
        )

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["removed"], sorted([str(first), str(second)]))
        self.assertEqual(report["kept"], [])
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())

    def test_missing_temp_root_is_ok_and_bounds_are_validated(self):
        report = cleanup_drill_folders(temp_root=self.base / "missing")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["removed"], [])
        self.assertEqual(report["kept"], [])
        with self.assertRaises(BackupError):
            cleanup_drill_folders(temp_root=self.temp_root, max_age_days=0)
        with self.assertRaises(BackupError):
            cleanup_drill_folders(temp_root=self.temp_root, keep=-1)
        with self.assertRaises(BackupError):
            cleanup_drill_folders(temp_root=self.temp_root, keep=True)

    def test_temp_folder_inside_workspace_is_refused(self):
        workspace_tmp = self.workspace / "tmp"
        workspace_tmp.mkdir()
        folder = workspace_tmp / "offgrid-restore-drill-inside"
        folder.mkdir()
        report = cleanup_drill_folders(
            temp_root=workspace_tmp,
            max_age_days=1,
            keep=0,
            workspace_root=self.workspace,
        )
        self.assertFalse(report["ok"])
        self.assertTrue(report["errors"])
        self.assertIn("inside the workspace", " ".join(report["errors"]))
        self.assertEqual(report["removed"], [])
        self.assertTrue(folder.is_dir())

    def test_link_like_drill_folder_is_skipped_and_never_removed(self):
        folder = self.make_folder("offgrid-restore-drill-link-like", 30)
        real_is_link = command_backup.is_link_like

        def marked(path):
            if Path(path) == folder:
                return True
            return real_is_link(path)

        with mock.patch.object(command_backup, "is_link_like", side_effect=marked):
            report = cleanup_drill_folders(
                temp_root=self.temp_root,
                max_age_days=1,
                keep=0,
                workspace_root=self.workspace,
            )

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["removed"], [])
        self.assertEqual(report["kept"], [])
        self.assertEqual(report["freed_bytes"], 0)
        self.assertIn(str(folder), report["skipped"])
        self.assertTrue(folder.is_dir())
        self.assertTrue((folder / "restored.txt").is_file())

    def test_links_are_skipped_and_never_followed(self):
        target = self.base / "outside-target"
        target.mkdir()
        target_file = target / "keep.txt"
        target_file.write_text("keep", encoding="utf-8")
        link = self.temp_root / "offgrid-restore-drill-link"
        try:
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symbolic links are not available: {exc}")

        report = cleanup_drill_folders(
            temp_root=self.temp_root,
            max_age_days=7,
            keep=0,
            workspace_root=self.workspace,
        )

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["removed"], [])
        self.assertEqual(report["kept"], [])
        self.assertIn(str(link), report["skipped"])
        self.assertTrue(link.is_symlink())
        self.assertTrue(target_file.is_file())
        self.assertEqual(target_file.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
