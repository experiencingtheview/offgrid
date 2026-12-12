import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from offgrid import _ed25519, install_manifest, release


def _build_portable_zip(root: Path) -> Path:
    staging = root / "offgrid-0.1.0"
    staging.mkdir()
    (staging / "offgrid.pyz").write_bytes(b"small portable app\n")
    (staging / "OffGrid.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (staging / "OffGrid.command").write_text("#!/bin/sh\n", encoding="utf-8")
    (staging / "OffGrid.bat").write_text("@echo off\n", encoding="utf-8")
    (staging / "README-FIRST.txt").write_text("start here\n", encoding="utf-8")
    manifest = install_manifest.build_manifest(
        staging,
        artifact_kind="portable",
        platform="any",
        version="0.1.0",
        created="2026-01-02T03:04:05Z",
    )
    install_manifest.write_manifest(staging, manifest)
    target = root / "offgrid-portable.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(staging.parent).as_posix())
    return target


def _load_script(name: str):
    script_path = Path(__file__).resolve().parent.parent / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace(".", "_"), script_path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rewrite_zip_member(source: Path, target: Path, member: str, data: bytes) -> None:
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_STORED
    ) as new:
        for info in old.infolist():
            payload = data if info.filename == member else old.read(info)
            new.writestr(info, payload)


class ReleaseSignatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.zip_path = _build_portable_zip(self.root)
        self.seed = bytes.fromhex(
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"
        )
        self.public = _ed25519.public_key(self.seed)
        self.key_id = release.key_id_for_public_key(self.public)
        self.keys = {self.key_id: self.public.hex()}
        self.manifest_path, self.signature_path = release.sign_release(
            self.zip_path, self.seed
        )

    def tearDown(self):
        self.temp.cleanup()

    def verify(self, **kwargs):
        return release.verify_release(
            self.zip_path,
            manifest_path=kwargs.pop("manifest_path", self.manifest_path),
            signature_path=kwargs.pop("signature_path", self.signature_path),
            public_keys=kwargs.pop("public_keys", self.keys),
            **kwargs,
        )

    def test_pinned_release_keys_are_well_formed(self):
        self.assertTrue(release.PINNED_PUBLIC_KEYS)
        for key_id, public_hex in release.PINNED_PUBLIC_KEYS.items():
            public = release.public_key_bytes(public_hex)
            self.assertEqual(release.key_id_for_public_key(public), key_id)

    def test_a_signed_release_verifies(self):
        report = self.verify()
        self.assertEqual(report.version, "0.1.0")
        self.assertEqual(report.tag, "v0.1.0")
        self.assertEqual(report.key_id, self.key_id)
        self.assertEqual(report.artifact, "offgrid-portable.zip")
        self.assertEqual(report.artifact_sha256, release._sha256_file(self.zip_path))
        self.assertGreater(report.checked_files, 0)

    def test_manifest_is_canonical_and_binds_the_install_manifest(self):
        manifest, data = release.load_manifest(self.manifest_path)
        self.assertEqual(data, release.manifest_bytes(manifest))
        with zipfile.ZipFile(self.zip_path) as archive:
            install_bytes = archive.read(
                "offgrid-0.1.0/install-manifest.json"
            )
        self.assertEqual(
            manifest["install_manifest"]["sha256"],
            release._sha256(install_bytes),
        )
        self.assertIn("offgrid-portable.zip", manifest["artifact"]["name"])

    def test_tampered_zip_bites_are_rejected(self):
        data = bytearray(self.zip_path.read_bytes())
        data[0] ^= 1
        self.zip_path.write_bytes(bytes(data))
        with self.assertRaisesRegex(release.ReleaseError, "SHA-256|size"):
            self.verify()

    def test_tampered_manifest_is_rejected(self):
        manifest, _ = release.load_manifest(self.manifest_path)
        manifest["version"] = "0.1.1"
        manifest["tag"] = "v0.1.1"
        self.manifest_path.write_bytes(release.manifest_bytes(manifest))
        with self.assertRaisesRegex(release.ReleaseError, "signature"):
            self.verify()

    def test_tampered_signature_is_rejected(self):
        text = self.signature_path.read_text(encoding="ascii")
        lines = text.splitlines()
        signature = lines[1].split(" ")[1]
        lines[1] = f"ed25519 {'0' if signature[0] != '0' else '1'}{signature[1:]}"
        self.signature_path.write_text("\n".join(lines) + "\n", encoding="ascii")
        with self.assertRaisesRegex(release.ReleaseError, "signature"):
            self.verify()

    def test_unknown_or_wrong_key_fails_closed(self):
        manifest, _ = release.load_manifest(self.manifest_path)
        manifest["key_id"] = "ed25519-" + "0" * 32
        self.manifest_path.write_bytes(release.manifest_bytes(manifest))
        with self.assertRaisesRegex(release.ReleaseError, "not pinned"):
            self.verify()

        manifest, _ = release.load_manifest(self.manifest_path)
        manifest["key_id"] = self.key_id
        self.manifest_path.write_bytes(release.manifest_bytes(manifest))
        wrong = _ed25519.public_key(bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"))
        with self.assertRaisesRegex(release.ReleaseError, "signature|pinned"):
            self.verify(public_keys={self.key_id: wrong.hex()})

    def test_missing_signature_is_rejected(self):
        self.signature_path.unlink()
        with self.assertRaises(release.ReleaseError):
            self.verify()

    def test_tampered_install_manifest_is_rejected_even_after_resigning(self):
        bad_zip = self.root / "tampered.zip"
        _rewrite_zip_member(
            self.zip_path,
            bad_zip,
            "offgrid-0.1.0/offgrid.pyz",
            b"tampered portable app\n",
        )
        manifest, _ = release.load_manifest(self.manifest_path)
        manifest["artifact"] = {
            "name": bad_zip.name,
            "size": bad_zip.stat().st_size,
            "sha256": release._sha256_file(bad_zip),
        }
        release.validate_manifest(manifest)
        data = release.manifest_bytes(manifest)
        signature = release.sign_bytes(self.seed, data)
        bad_manifest = self.root / "bad-release.json"
        bad_signature = self.root / "bad-release.json.sig"
        bad_manifest.write_bytes(data)
        bad_signature.write_bytes(release.signature_bytes(signature))
        with self.assertRaisesRegex(release.ReleaseError, "install manifest"):
            release.verify_release(
                bad_zip,
                manifest_path=bad_manifest,
                signature_path=bad_signature,
                public_keys=self.keys,
            )

    def test_build_manifest_rejects_a_corrupt_zip(self):
        bad = self.root / "not-a-bundle.zip"
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("README.txt", "no manifest")
        with self.assertRaises(release.ReleaseError):
            release.build_manifest(bad, key_id=self.key_id)

    def test_malformed_signature_envelope_is_rejected(self):
        self.signature_path.write_text("not a signature\n", encoding="ascii")
        with self.assertRaises(release.ReleaseError):
            self.verify()

    def test_standalone_verifier_script_uses_the_pinned_key(self):
        module = _load_script("verify_release.py")
        output = StringIO()
        with patch.dict(release.PINNED_PUBLIC_KEYS, self.keys, clear=True), patch(
            "sys.stdout", output
        ):
            code = module.main([str(self.zip_path), "--json"])
        self.assertEqual(code, 0)
        self.assertIn(self.key_id, output.getvalue())

    def test_sign_script_refuses_an_unpinned_key_and_can_sign_a_pinned_one(self):
        module = _load_script("sign_release.py")
        key_path = self.root / "release.key"
        key_path.write_text(self.seed.hex() + "\n", encoding="ascii")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        output_dir = self.root / "signed"
        with patch.dict(release.PINNED_PUBLIC_KEYS, {}, clear=True), patch(
            "sys.stderr", StringIO()
        ):
            self.assertEqual(
                module.main(
                    [
                        str(self.zip_path),
                        "--key",
                        str(key_path),
                        "--output-dir",
                        str(output_dir),
                    ]
                ),
                1,
            )
        with patch.dict(release.PINNED_PUBLIC_KEYS, self.keys, clear=True), patch(
            "sys.stdout", StringIO()
        ):
            self.assertEqual(
                module.main(
                    [
                        str(self.zip_path),
                        "--key",
                        str(key_path),
                        "--output-dir",
                        str(output_dir),
                        "--json",
                    ]
                ),
                0,
            )
        report = release.verify_release(
            self.zip_path,
            manifest_path=output_dir / release.MANIFEST_NAME,
            signature_path=output_dir / release.SIGNATURE_NAME,
            public_keys=self.keys,
        )
        self.assertEqual(report.key_id, self.key_id)

    def test_read_signing_seed_requires_a_private_file(self):
        key_path = self.root / "release.key"
        key_path.write_text(self.seed.hex() + "\n", encoding="ascii")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        self.assertEqual(release.read_signing_seed(key_path), self.seed)
        if os.name != "nt":
            try:
                os.chmod(key_path, 0o644)
            except OSError:
                pass
            with self.assertRaisesRegex(release.ReleaseError, "readable"):
                release.read_signing_seed(key_path)


if __name__ == "__main__":
    unittest.main()
