"""Low-bandwidth update manager: status, size before download, signatures, apply, rollback."""

import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from offgrid import _ed25519, install_manifest, install_transaction, release, update_manager

SEED = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
PUBLIC = _ed25519.public_key(SEED)
KEY_ID = release.key_id_for_public_key(PUBLIC)
KEYS = {KEY_ID: PUBLIC.hex()}


def _make_pyz(path: Path, version: str) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("__main__.py", f'print("{version}")\n')
        archive.writestr("offgrid/__init__.py", f'__version__ = "{version}"\n')


def _make_portable_zip(root: Path, version: str) -> Path:
    staging = root / f"offgrid-{version}"
    staging.mkdir()
    _make_pyz(staging / "offgrid.pyz", version)
    for name in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat", "README-FIRST.txt"):
        (staging / name).write_text("x\n", encoding="utf-8")
    manifest = install_manifest.build_manifest(
        staging,
        artifact_kind="portable",
        platform="any",
        version=version,
        created="2026-01-02T03:04:05Z",
    )
    install_manifest.write_manifest(staging, manifest)
    target = root / f"offgrid-{version}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(staging.parent).as_posix())
    return target


def _release_dir(root: Path, version: str) -> Path:
    folder = root / f"release-{version}"
    folder.mkdir()
    source = _make_portable_zip(root, version)
    shutil.move(str(source), str(folder / "offgrid-portable.zip"))
    release.sign_release(folder / "offgrid-portable.zip", SEED)
    return folder


class UpdateCheckTests(unittest.TestCase):
    def test_offline_or_no_source_says_offline_not_current(self):
        with tempfile.TemporaryDirectory() as temp:
            for kwargs in ({"source": ""}, {"source": str(Path(temp) / "x"), "offline": True}):
                result = update_manager.check_for_update(Path(temp) / "ws", current_version="1.0.0", **kwargs)
                self.assertEqual(result["status"], "offline")
                self.assertIn("Offline", result["headline"])
                self.assertIn("still running version 1.0.0", result["detail"])
                self.assertFalse(result["auto_update"])
                self.assertIn("nothing is downloaded or installed", "\n".join(update_manager.format_check(result)).lower())

    def test_current_and_update_available_show_size_before_download(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = _release_dir(root, "2.0.0")
            ws = root / "ws"
            ws.mkdir()
            older = update_manager.check_for_update(
                ws, current_version="1.0.0", source=str(source), public_keys=KEYS
            )
            self.assertEqual(older["status"], "update_available")
            self.assertIn("Update available", older["headline"])
            self.assertGreater(older["size_bytes"], 0)
            self.assertTrue(older["size_human"])
            self.assertTrue(older["signature_verified"])
            self.assertTrue(older["download_required"])
            self.assertFalse(older["downloaded"])
            self.assertFalse((ws / ".offgrid" / "update-manager" / "pending").exists())
            self.assertIn("Download size", "\n".join(update_manager.format_check(older)))

            same = update_manager.check_for_update(
                ws, current_version="2.0.0", source=str(source), public_keys=KEYS
            )
            self.assertEqual(same["status"], "current")
            self.assertEqual(same["headline"], "You are current.")

    def test_untrusted_key_or_tampered_manifest_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = _release_dir(root, "2.0.0")
            ws = root / "ws"
            ws.mkdir()
            result = update_manager.check_for_update(
                ws, current_version="1.0.0", source=str(source), public_keys={}
            )
            self.assertEqual(result["status"], "error")
            self.assertFalse(result["ok"])
            self.assertIn("not trusted", result["detail"])
            signature = source / "offgrid-release.json.sig"
            raw = signature.read_bytes()
            # Flip one hex digit inside the detached signature envelope.
            text = raw.decode("utf-8")
            index = text.rfind('"signature": "') + len('"signature": "')
            flipped = "0" if text[index] != "0" else "1"
            signature.write_text(text[:index] + flipped + text[index + 1 :], encoding="utf-8")
            tampered = update_manager.check_for_update(
                ws, current_version="1.0.0", source=str(source), public_keys=KEYS
            )
            self.assertEqual(tampered["status"], "error")
            self.assertIn("signature", tampered["detail"].lower())

    def test_download_then_apply_then_rollback_with_real_installer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / "app"
            app.mkdir()
            extracted = root / "extracted"
            extracted.mkdir()
            with zipfile.ZipFile(_make_portable_zip(root, "1.0.0")) as archive:
                archive.extractall(extracted)
            install_transaction.install_directory(
                extracted / "offgrid-1.0.0", app, force=True, allow_missing_assets=True
            )
            self.assertEqual(update_manager._install_version(app), "1.0.0")
            source = _release_dir(root, "2.0.0")
            ws = root / "ws"
            ws.mkdir()
            downloaded = update_manager.download_update(ws, source=str(source), public_keys=KEYS)
            self.assertTrue(downloaded["ok"])
            self.assertTrue(downloaded["signature_verified"])
            self.assertEqual(downloaded["version"], "2.0.0")
            pending = update_manager.load_pending(ws)
            self.assertTrue(pending["verified"])
            reused = update_manager.download_update(ws, source=str(source), public_keys=KEYS)
            self.assertTrue(reused["reused_existing"])
            applied = update_manager.apply_update(ws, app, public_keys=KEYS)
            self.assertEqual(applied["status"], "applied")
            self.assertEqual(applied["version"], "2.0.0")
            self.assertEqual(applied["previous_version"], "1.0.0")
            self.assertTrue(applied["recovery_archive"])
            self.assertTrue(applied["rollback_available"])
            self.assertEqual(
                subprocess.check_output([sys.executable, str(app / "offgrid.pyz"), "--version"], text=True).strip(),
                "2.0.0",
            )
            rolled = update_manager.rollback_update(ws, app)
            self.assertEqual(rolled["status"], "rolled_back")
            self.assertEqual(rolled["version"], "1.0.0")
            self.assertEqual(
                subprocess.check_output([sys.executable, str(app / "offgrid.pyz"), "--version"], text=True).strip(),
                "1.0.0",
            )

    def test_url_artifact_download_uses_https_only_opener(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = _release_dir(root, "2.0.0")
            ws = root / "ws"
            ws.mkdir()
            manifest_data = (source / update_manager.MANIFEST_NAME).read_bytes()
            signature_data = (source / update_manager.SIGNATURE_NAME).read_bytes()
            artifact_name = release.parse_manifest(manifest_data)["artifact"]["name"]

            def fetcher(url, max_bytes, timeout):
                if url.endswith("/" + update_manager.MANIFEST_NAME):
                    return manifest_data
                if url.endswith("/" + update_manager.SIGNATURE_NAME):
                    return signature_data
                raise AssertionError(url)

            captured = {}

            def fake_download(url, destination, **kwargs):
                captured["url"] = url
                captured["kwargs"] = kwargs
                shutil.copy2(source / artifact_name, destination)
                return Path(destination)

            with patch.object(update_manager.downloads, "download", fake_download):
                result = update_manager.download_update(
                    ws, source="https://example.test/release", public_keys=KEYS, fetcher=fetcher
                )
            self.assertTrue(result["ok"])
            self.assertEqual(captured["url"], f"https://example.test/release/{artifact_name}")
            self.assertIsInstance(captured["kwargs"]["opener"], urllib.request.OpenerDirector)

    def test_apply_without_pending_or_rollback_without_archive_fails_plainly(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / "app"
            app.mkdir()
            with self.assertRaises(update_manager.UpdateError) as caught:
                update_manager.apply_update(root, app)
            self.assertIn("no verified pending update", str(caught.exception))
            with self.assertRaises(update_manager.UpdateError) as caught:
                update_manager.rollback_update(root, app)
            self.assertIn("no valid recovery archive", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
