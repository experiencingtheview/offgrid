"""Tests for field-pack signing and previous-generation rollback."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from offgrid import _ed25519, field_pack, release
from offgrid.field_pack import (
    FieldPackError,
    build_pack,
    describe_pack,
    rollback_pack,
    sign_pack,
    update_pack,
    verify_pack,
    verify_pack_signature,
)

SEED_A = bytes(range(32))
SEED_B = bytes(range(32, 64))
PUBLIC_A = _ed25519.public_key(SEED_A)
PUBLIC_B = _ed25519.public_key(SEED_B)
KEY_A = release.key_id_for_public_key(PUBLIC_A)
KEY_B = release.key_id_for_public_key(PUBLIC_B)
TRUST_A = {KEY_A: PUBLIC_A.hex()}
TRUST_B = {KEY_B: PUBLIC_B.hex()}
TRUST_BOTH = {KEY_A: PUBLIC_A.hex(), KEY_B: PUBLIC_B.hex()}


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _tree(root: Path) -> dict:
    result = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[relative] = ("link", os.readlink(path))
        elif path.is_file():
            result[relative] = ("file", path.read_bytes())
        elif path.is_dir():
            result[relative] = ("dir",)
    return result


def make_source(base: Path):
    app = base / "source-app"
    workspace = base / "source-workspace"
    runtime = app / "runtime" / "llama"
    _write(runtime / "llama-server", b"engine v1")
    _write(runtime / "ggml.dll", b"library v1")
    _write(
        runtime / ".offgrid-runtime.json",
        json.dumps({"version": "b9001", "platform": "any"}).encode("utf-8"),
    )
    if os.name == "posix":
        (runtime / "llama-server").chmod(0o755)
    _write(app / "models" / "model-a.gguf", b"MODEL-A-V1")
    _write(app / "models" / "model-b.gguf", b"MODEL-B-V1")
    library = workspace / "offgrid-library"
    _write(library / "notes" / "water.md", b"# Water v1\n")
    _write(library / "guides" / "fire.md", b"# Fire v1\n")
    return app, workspace


def rewrite_zip(source: Path, destination: Path, *, replace=None, add=None, remove=None):
    replace = dict(replace or {})
    add = dict(add or {})
    remove = set(remove or ())
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(destination, "w") as zout:
        for info in zin.infolist():
            if info.filename in remove:
                continue
            data = zin.read(info.filename)
            if info.filename in replace:
                data = replace[info.filename]
            zout.writestr(info.filename, data)
        for name, data in add.items():
            zout.writestr(name, data)


class FieldPackSigningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app, self.workspace = make_source(self.root / "source")

    def _build(self, output, *, seed=None, version="field-v1"):
        return build_pack(
            self.app,
            output,
            workspace=self.workspace,
            version=version,
            platform="any",
            created="2026-01-02T03:04:05Z",
            models=["model-a.gguf"],
            library_files=["notes/water.md"],
            signing_key=seed,
        )

    def _update(self, pack, *, version="field-v2", **kwargs):
        return update_pack(
            pack,
            self.app,
            version=version,
            created="2026-02-03T04:05:06Z",
            **kwargs,
        )

    def _signature_bytes(self, pack: Path) -> bytes:
        if pack.is_dir():
            return (pack / field_pack.SIGNATURE_NAME).read_bytes()
        with zipfile.ZipFile(pack) as archive:
            return archive.read(field_pack.SIGNATURE_NAME)

    def test_build_signed_zip_and_folder_verify_describe_and_tamper(self):
        for name in ("pack.zip", "pack-dir"):
            with self.subTest(pack=name):
                output = self.root / name
                result = self._build(output, seed=SEED_A)
                self.assertTrue(result.signed)
                self.assertEqual(result.signature_key_id, KEY_A)
                self.assertEqual(result.as_dict()["signed"], True)
                self.assertEqual(result.as_dict()["signature_key_id"], KEY_A)
                report = verify_pack(
                    output, trusted_keys=TRUST_A, require_signature=True
                )
                self.assertTrue(report.signed)
                self.assertTrue(report.signature_verified)
                self.assertEqual(report.signature_key_id, KEY_A)
                self.assertEqual(report.signature_error, "")
                with self.assertRaisesRegex(FieldPackError, "not trusted"):
                    verify_pack(output)
                with self.assertRaisesRegex(FieldPackError, "not trusted"):
                    verify_pack(output, trusted_keys=TRUST_B)
                with self.assertRaisesRegex(FieldPackError, "not trusted"):
                    verify_pack_signature(output, trusted_keys=TRUST_B)
                status = verify_pack_signature(
                    output, trusted_keys=TRUST_A, require_signature=True
                )
                self.assertTrue(status["signed"])
                self.assertTrue(status["verified"])
                self.assertEqual(status["key_id"], KEY_A)
                description = describe_pack(output, trusted_keys=TRUST_A)
                self.assertTrue(description["signed"])
                self.assertTrue(description["signature_verified"])
                self.assertEqual(description["signature_key_id"], KEY_A)
                self.assertEqual(description["signature_error"], "")
                unverified = describe_pack(output, verify=False)
                self.assertTrue(unverified["signed"])
                self.assertFalse(unverified["signature_verified"])
                self.assertIn("not trusted", unverified["signature_error"])
                manifest = report.manifest
                paths = [entry["path"] for entry in manifest["files"]]
                self.assertNotIn(field_pack.SIGNATURE_NAME, paths)
                self.assertNotIn(field_pack.MANIFEST_NAME, paths)
                if output.is_dir():
                    self.assertTrue((output / field_pack.SIGNATURE_NAME).is_file())
                else:
                    with zipfile.ZipFile(output) as archive:
                        names = archive.namelist()
                        self.assertEqual(names.count(field_pack.SIGNATURE_NAME), 1)
                        self.assertIn(field_pack.MANIFEST_NAME, names)

                # A changed manifest makes the signature fail.
                tampered = self.root / ("tampered-" + name)
                if output.is_dir():
                    import shutil

                    shutil.copytree(output, tampered)
                    manifest_path = tampered / field_pack.MANIFEST_NAME
                    data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    data["version"] = "evil"
                    manifest_path.write_text(
                        json.dumps(data, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                else:
                    with zipfile.ZipFile(output) as archive:
                        data = json.loads(archive.read(field_pack.MANIFEST_NAME))
                        data["version"] = "evil"
                    rewrite_zip(
                        output,
                        tampered,
                        replace={
                            field_pack.MANIFEST_NAME: json.dumps(
                                data, indent=2, sort_keys=True
                            ).encode("utf-8")
                            + b"\n"
                        },
                    )
                with self.assertRaisesRegex(
                    FieldPackError, "signature does not match|signature mismatch"
                ):
                    verify_pack(tampered, trusted_keys=TRUST_A)

                # A changed signature value fails.
                bad_sig = self.root / ("bad-sig-" + name)
                if output.is_dir():
                    import shutil

                    shutil.copytree(output, bad_sig)
                    sig_path = bad_sig / field_pack.SIGNATURE_NAME
                    payload = json.loads(sig_path.read_text(encoding="utf-8"))
                    payload["signature"] = ("0" if payload["signature"][0] != "0" else "1") + payload["signature"][1:]
                    sig_path.write_text(
                        json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
                    )
                else:
                    with zipfile.ZipFile(output) as archive:
                        payload = json.loads(archive.read(field_pack.SIGNATURE_NAME))
                    payload["signature"] = (
                        "0" if payload["signature"][0] != "0" else "1"
                    ) + payload["signature"][1:]
                    rewrite_zip(
                        output,
                        bad_sig,
                        replace={
                            field_pack.SIGNATURE_NAME: (
                                json.dumps(payload, sort_keys=True) + "\n"
                            ).encode("ascii")
                        },
                    )
                with self.assertRaisesRegex(
                    FieldPackError, "signature mismatch"
                ):
                    verify_pack(bad_sig, trusted_keys=TRUST_A)

    def test_unsigned_allowed_required_sign_pack_and_resign(self):
        output = self.root / "unsigned.zip"
        result = self._build(output)
        self.assertFalse(result.signed)
        report = verify_pack(output)
        self.assertFalse(report.signed)
        self.assertFalse(report.signature_verified)
        with self.assertRaisesRegex(FieldPackError, "not signed"):
            verify_pack(output, require_signature=True)
        with self.assertRaisesRegex(FieldPackError, "not signed"):
            verify_pack_signature(output, require_signature=True)

    def test_unsigned_sign_pack_flow(self):
        for name in ("sign-me.zip", "sign-me-dir"):
            with self.subTest(pack=name):
                output = self.root / name
                self._build(output)
                signed = sign_pack(output, SEED_A, trusted_keys=TRUST_A)
                self.assertTrue(signed.signed)
                self.assertTrue(signed.signature_verified)
                self.assertEqual(signed.signature_key_id, KEY_A)
                verify_pack(output, trusted_keys=TRUST_A, require_signature=True)
                with self.assertRaisesRegex(FieldPackError, "already signed"):
                    sign_pack(output, SEED_A, trusted_keys=TRUST_A)
                replaced = sign_pack(
                    output, SEED_B, trusted_keys=TRUST_A, replace=True
                )
                self.assertEqual(replaced.signature_key_id, KEY_B)
                self.assertTrue(replaced.signature_verified)
                verify_pack(output, trusted_keys=TRUST_B, require_signature=True)
                with self.assertRaisesRegex(FieldPackError, "not trusted"):
                    verify_pack(output, trusted_keys=TRUST_A)
                if output.is_file():
                    with zipfile.ZipFile(output) as archive:
                        self.assertEqual(
                            archive.namelist().count(field_pack.SIGNATURE_NAME), 1
                        )

    def test_sign_pack_accepts_a_key_file_and_requires_canonical_manifest(self):
        output = self.root / "keyfile.zip"
        self._build(output)
        key_file = self.root / "field-signing.key"
        key_file.write_text(SEED_A.hex() + "\n", encoding="ascii")
        if os.name == "posix":
            key_file.chmod(0o600)
        signed = sign_pack(output, key_file, trusted_keys=TRUST_A)
        self.assertEqual(signed.signature_key_id, KEY_A)
        self.assertEqual(field_pack.key_id_for_signing_key(key_file), KEY_A)
        if os.name == "posix":
            key_file.chmod(0o644)
            with self.assertRaisesRegex(FieldPackError, "readable by other users"):
                sign_pack(output, key_file, trusted_keys=TRUST_A)
            key_file.chmod(0o600)

    def test_sign_pack_rejects_noncanonical_manifest_and_bad_keys(self):
        output = self.root / "noncanonical.zip"
        self._build(output)
        with zipfile.ZipFile(output) as archive:
            manifest = json.loads(archive.read(field_pack.MANIFEST_NAME))
        rewrite_zip(
            output,
            output.with_suffix(".tmp.zip"),
            replace={field_pack.MANIFEST_NAME: json.dumps(manifest).encode("utf-8")},
        )
        os.replace(output.with_suffix(".tmp.zip"), output)
        verify_pack(output)
        with self.assertRaisesRegex(FieldPackError, "not canonical"):
            sign_pack(output, SEED_A, trusted_keys=TRUST_A)
        with self.assertRaisesRegex(FieldPackError, "32-byte"):
            sign_pack(output, b"short")
        with self.assertRaisesRegex(FieldPackError, "does not match"):
            verify_pack(output, trusted_keys={KEY_B: PUBLIC_A.hex()})

    def test_duplicate_and_nested_signature_members_rejected(self):
        output = self.root / "dup.zip"
        self._build(output)
        duplicate = self.root / "duplicate.zip"
        with zipfile.ZipFile(output) as zin, zipfile.ZipFile(duplicate, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info, zin.read(info.filename))
            zout.writestr(field_pack.SIGNATURE_NAME, b"one")
            zout.writestr(field_pack.SIGNATURE_NAME, b"two")
        with self.assertRaisesRegex(FieldPackError, "duplicate zip member"):
            verify_pack(duplicate)
        nested = self.root / "nested.zip"
        rewrite_zip(
            output,
            nested,
            add={"sub/" + field_pack.SIGNATURE_NAME: b"{}"},
        )
        with self.assertRaisesRegex(FieldPackError, "unexpected file"):
            verify_pack(nested)

    def test_signed_update_refuses_without_key_and_allow_unsigned_drops_signature(self):
        for name in ("signed.zip", "signed-dir"):
            with self.subTest(pack=name):
                pack = self.root / (name + "-a")
                self._build(pack, seed=SEED_A)
                before = _tree(pack) if pack.is_dir() else pack.read_bytes()
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
                with self.assertRaisesRegex(FieldPackError, "signed; pass a signing key"):
                    self._update(pack, trusted_keys=TRUST_A)
                after = _tree(pack) if pack.is_dir() else pack.read_bytes()
                self.assertEqual(after, before)
                dry = self._update(
                    pack,
                    version="field-v2-dry",
                    dry_run=True,
                    trusted_keys=TRUST_A,
                    signing_key=SEED_A,
                )
                self.assertTrue(dry.signed)
                self.assertEqual(dry.signature_key_id, KEY_A)
                self.assertEqual(_tree(pack) if pack.is_dir() else pack.read_bytes(), before)

                drop = self._update(
                    pack, trusted_keys=TRUST_A, allow_unsigned=True
                )
                self.assertFalse(drop.signed)
                self.assertEqual(drop.signature_key_id, "")
                unsigned = verify_pack(pack)
                self.assertFalse(unsigned.signed)
                with self.assertRaisesRegex(FieldPackError, "not signed"):
                    verify_pack(pack, require_signature=True)
                restored = rollback_pack(pack, trusted_keys=TRUST_A)
                self.assertTrue(restored.signed)
                self.assertTrue(restored.signature_verified)
                self.assertEqual(restored.signature_key_id, KEY_A)
                report = verify_pack(
                    pack, trusted_keys=TRUST_A, require_signature=True
                )
                self.assertTrue(report.signature_verified)
                self.assertEqual(report.version, "field-v1")
                self.assertTrue(Path(restored.failed_copy).exists())

    def test_signed_update_resigns_and_rollback_restores_old_signature(self):
        for name in ("resign.zip", "resign-dir"):
            with self.subTest(pack=name):
                pack = self.root / name
                self._build(pack, seed=SEED_A)
                old_signature = self._signature_bytes(pack)
                old_manifest = _tree(pack) if pack.is_dir() else None
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
                result = self._update(
                    pack,
                    trusted_keys=TRUST_A,
                    signing_key=SEED_B,
                )
                self.assertTrue(result.signed)
                self.assertEqual(result.signature_key_id, KEY_B)
                self.assertTrue(result.previous)
                report = verify_pack(
                    pack, trusted_keys=TRUST_B, require_signature=True
                )
                self.assertEqual(report.signature_key_id, KEY_B)
                self.assertEqual(report.version, "field-v2")
                new_signature = self._signature_bytes(pack)
                self.assertNotEqual(new_signature, old_signature)
                restored = rollback_pack(pack, trusted_keys=TRUST_A)
                self.assertTrue(restored.signed)
                self.assertTrue(restored.signature_verified)
                self.assertEqual(restored.signature_key_id, KEY_A)
                report = verify_pack(
                    pack, trusted_keys=TRUST_A, require_signature=True
                )
                self.assertEqual(report.version, "field-v1")
                self.assertEqual(report.signature_key_id, KEY_A)
                self.assertEqual(self._signature_bytes(pack), old_signature)
                if old_manifest is not None:
                    self.assertEqual(_tree(pack), old_manifest)
                failed = Path(restored.failed_copy)
                self.assertTrue(failed.exists())
                failed_report = verify_pack(
                    failed, trusted_keys=TRUST_B, require_signature=True
                )
                self.assertEqual(failed_report.version, "field-v2")

    def test_rollback_zip_and_folder_quarantine_and_bounds(self):
        for name in ("roll.zip", "roll-dir"):
            with self.subTest(pack=name):
                pack = self.root / name
                self._build(pack, version="field-v1")
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
                self._update(pack, version="field-v2")
                verify_pack(pack, platform="any")
                self.assertEqual(
                    verify_pack(pack).version, "field-v2"
                )
                previous = field_pack._previous_path(pack)
                self.assertTrue(previous.exists())
                restored = rollback_pack(pack)
                self.assertEqual(restored.version, "field-v1")
                self.assertEqual(restored.restored_from, str(previous))
                self.assertTrue(Path(restored.failed_copy).exists())
                self.assertFalse(previous.exists())
                self.assertEqual(verify_pack(pack).version, "field-v1")
                failed_report = verify_pack(Path(restored.failed_copy))
                self.assertEqual(failed_report.version, "field-v2")
                with self.assertRaisesRegex(FieldPackError, "no previous"):
                    rollback_pack(pack)
                leftovers = [
                    item.name
                    for item in self.root.iterdir()
                    if item.name in (
                        field_pack._zip_update_stage_path(pack).name,
                        field_pack._rollback_stage_path(pack).name,
                    )
                ]
                self.assertEqual(leftovers, [])

                pack2 = self.root / ("bounded-" + name)
                self._build(pack2, version="field-v1")
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
                self._update(pack2, version="field-v2")
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v4")
                self._update(pack2, version="field-v3")
                self.assertEqual(verify_pack(pack2).version, "field-v3")
                restored2 = rollback_pack(pack2)
                self.assertEqual(restored2.version, "field-v2")
                self.assertEqual(
                    verify_pack(Path(restored2.failed_copy)).version, "field-v3"
                )
                with self.assertRaisesRegex(FieldPackError, "no previous"):
                    rollback_pack(pack2)

    def test_rollback_refuses_missing_or_damaged_previous_without_changes(self):
        for name in ("damaged.zip", "damaged-dir"):
            with self.subTest(pack=name):
                pack = self.root / name
                self._build(pack, version="field-v1")
                _write(
                    self.app / "runtime" / "llama" / "llama-server",
                    ("engine v2 " + name).encode("utf-8"),
                )
                self._update(pack, version="field-v2")
                previous = field_pack._previous_path(pack)
                if pack.is_dir():
                    target = previous / "files" / "runtime" / "llama" / "llama-server"
                    target.write_bytes(b"corrupt")
                else:
                    previous.write_bytes(b"not a zip pack")
                before = _tree(pack) if pack.is_dir() else pack.read_bytes()
                failed = field_pack._failed_path(pack)
                with self.assertRaises(FieldPackError):
                    rollback_pack(pack)
                self.assertEqual(
                    _tree(pack) if pack.is_dir() else pack.read_bytes(), before
                )
                self.assertFalse(failed.exists())
                self.assertTrue(previous.exists())

        pack = self.root / "never-updated.zip"
        self._build(pack)
        before = pack.read_bytes()
        with self.assertRaisesRegex(FieldPackError, "no previous"):
            rollback_pack(pack)
        self.assertEqual(pack.read_bytes(), before)

    def test_rollback_refuses_untrusted_signed_previous(self):
        for name in ("trust.zip", "trust-dir"):
            with self.subTest(pack=name):
                pack = self.root / name
                self._build(pack, seed=SEED_A)
                _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
                self._update(pack, trusted_keys=TRUST_A, signing_key=SEED_A)
                before = _tree(pack) if pack.is_dir() else pack.read_bytes()
                with self.assertRaisesRegex(FieldPackError, "not trusted"):
                    rollback_pack(pack)
                self.assertEqual(
                    _tree(pack) if pack.is_dir() else pack.read_bytes(), before
                )

    def test_keep_previous_false_drops_retained_generation(self):
        pack = self.root / "nokeep.zip"
        self._build(pack, version="field-v1")
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
        result = self._update(pack, version="field-v2")
        self.assertTrue(field_pack._previous_path(pack).exists())
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
        result = self._update(pack, version="field-v3", keep_previous=False)
        self.assertEqual(result.previous, "")
        self.assertFalse(field_pack._previous_path(pack).exists())
        with self.assertRaisesRegex(FieldPackError, "no previous"):
            rollback_pack(pack)

    def test_interrupted_zip_update_and_rollback_recovery(self):
        pack = self.root / "recover.zip"
        self._build(pack, version="field-v1")
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
        self._update(pack, version="field-v2")
        previous = field_pack._previous_path(pack)
        # Simulate a crash after the old previous was removed and the current
        # pack was moved to the previous slot, before the stage was activated.
        previous.unlink()
        os.replace(pack, previous)
        stage = field_pack._zip_update_stage_path(pack)
        stage.write_bytes(b"incomplete stage")
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
        result = self._update(pack, version="field-v3")
        self.assertEqual(result.manifest["version"], "field-v3")
        self.assertFalse(stage.exists())
        self.assertEqual(verify_pack(pack).version, "field-v3")
        restored = rollback_pack(pack)
        self.assertEqual(restored.version, "field-v2")
        self.assertEqual(verify_pack(pack).version, "field-v2")

    def test_interrupted_directory_rollback_completes_verified_stage(self):
        pack = self.root / "recover-dir"
        self._build(pack, version="field-v1")
        v1_copy = self.root / "v1-copy"
        import shutil

        shutil.copytree(pack, v1_copy)
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v2")
        self._update(pack, version="field-v2")
        failed = field_pack._failed_path(pack)
        os.replace(pack, failed)
        stage = field_pack._rollback_stage_path(pack)
        shutil.copytree(v1_copy, stage)
        previous = field_pack._previous_path(pack)
        # `rollback_pack` first finishes the interrupted rollback (stage to
        # pack, previous removed), then reports that no second rollback is
        # available.  The completed rollback must be intact.
        with self.assertRaisesRegex(FieldPackError, "no previous"):
            rollback_pack(pack)
        self.assertEqual(verify_pack(pack).version, "field-v1")
        self.assertEqual(verify_pack(failed).version, "field-v2")
        self.assertFalse(previous.exists())
        self.assertFalse(stage.exists())

    def test_legacy_signed_pack_cannot_be_updated_silently(self):
        pack = self.root / "legacy.zip"
        self._build(pack, seed=SEED_A)
        with self.assertRaisesRegex(FieldPackError, "signed; pass a signing key"):
            update_pack(
                pack,
                self.app,
                version="field-v2",
                created="2026-02-03T04:05:06Z",
                trusted_keys=TRUST_A,
            )


if __name__ == "__main__":
    unittest.main()
