"""The staged site bundle is the verified release plus the site files."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import _ed25519, release  # noqa: E402
from scripts import site_provenance  # noqa: E402
from scripts.stage_site_release import (  # noqa: E402
    SiteBundleError,
    check_upload_limits,
    stage_release,
    verify_bundle,
)
from tests import public_site_archive  # noqa: E402

COMMIT = "a" * 40


def _site_zip() -> Path:
    return public_site_archive(ROOT)


ZIP = _site_zip()


class SiteReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dist = self.root / "dist"
        self.dist.mkdir()
        shutil.copy2(ZIP, self.dist / "offgrid-portable.zip")
        self.seed = bytes(range(32))
        public = _ed25519.public_key(self.seed)
        self.keys = {release.key_id_for_public_key(public): public.hex()}
        release.sign_release(
            self.dist / "offgrid-portable.zip",
            self.seed,
            output_dir=self.dist,
            tag="v0.1.0",
        )
        digest = hashlib.sha256(
            (self.dist / "offgrid-portable.zip").read_bytes()
        ).hexdigest()
        (self.dist / "SHA256SUMS").write_text(
            f"{digest}  offgrid-portable.zip\n", encoding="utf-8"
        )
        self.output = self.root / "site-release"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _stage(self, **overrides: Any) -> tuple:
        output = Path(overrides.pop("output", self.output))
        values: Dict[str, Any] = {
            "repo": ROOT,
            "tag": "v0.1.0",
            "commit": COMMIT,
            "deploy_id": "12345-1",
            "deployed_at": "2026-11-23T00:00:00Z",
            "force": True,
            "public_keys": self.keys,
        }
        values.update(overrides)
        return stage_release(self.dist, output, **values)

    def _staged_zip(self, digest: str) -> Path:
        return self.output / "public" / site_provenance.artifact_name(digest)

    def test_bundle_contains_the_exact_signed_artifact(self) -> None:
        report, deployment = self._stage()
        staged_zip = self._staged_zip(report.artifact_sha256)
        self.assertEqual(staged_zip.read_bytes(), ZIP.read_bytes())
        self.assertEqual(
            hashlib.sha256(staged_zip.read_bytes()).hexdigest(),
            report.artifact_sha256,
        )
        self.assertFalse((self.output / "public" / "offgrid-portable.zip").exists())
        self.assertEqual(
            sorted((self.output / "public").glob("offgrid-portable*.zip")),
            [staged_zip],
        )
        self.assertEqual(report.version, "0.1.0")
        self.assertEqual(report.tag, "v0.1.0")
        self.assertEqual(deployment["commit"], COMMIT)
        self.assertEqual(deployment["artifact_sha256"], report.artifact_sha256)
        self.assertEqual(deployment["deploy_id"], "12345-1")
        self.assertEqual(deployment["deployed_at"], "2026-11-23T00:00:00Z")
        self.assertEqual(
            verify_bundle(self.output, public_keys=self.keys),
            (report, deployment),
        )

    def test_bundle_records_release_asset_size(self) -> None:
        report, deployment = self._stage()
        self.assertEqual(deployment["artifact_size"], report.artifact_size)
        stored = json.loads(
            (self.output / "public" / site_provenance.DEPLOYMENT_ASSET).read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(stored["artifact_size"], report.artifact_size)

    def test_bundle_verification_requires_asset_size(self) -> None:
        self._stage()
        path = self.output / "public" / site_provenance.DEPLOYMENT_ASSET
        original = json.loads(path.read_text(encoding="utf-8"))
        record = dict(original)
        record.pop("artifact_size")
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("artifact_size", str(caught.exception))

    def test_bundle_verification_rejects_wrong_asset_size(self) -> None:
        self._stage()
        path = self.output / "public" / site_provenance.DEPLOYMENT_ASSET
        original = json.loads(path.read_text(encoding="utf-8"))
        record = dict(original)
        record["artifact_size"] = original["artifact_size"] + 1
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("size", str(caught.exception))

    def test_bundle_verification_rejects_an_altered_deployment_digest(self) -> None:
        self._stage()
        path = self.output / "public" / site_provenance.DEPLOYMENT_ASSET
        deployment = json.loads(path.read_text(encoding="utf-8"))
        deployment["artifact_sha256"] = "0" * 64
        path.write_text(json.dumps(deployment), encoding="utf-8")
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("artifact digest does not match the release", str(caught.exception))

    def test_bundle_verification_rejects_a_missing_signature(self) -> None:
        self._stage()
        (self.output / "public" / "offgrid-release.json.sig").unlink()
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("signature", str(caught.exception))

    def test_bundle_verification_rejects_a_modified_artifact(self) -> None:
        report, _deployment = self._stage()
        path = self._staged_zip(report.artifact_sha256)
        data = bytearray(path.read_bytes())
        data[0] ^= 0xFF
        path.write_bytes(bytes(data))
        with self.assertRaises(SiteBundleError):
            verify_bundle(self.output, public_keys=self.keys)

    def test_bundle_rejects_a_stable_named_copy(self) -> None:
        report, _deployment = self._stage()
        hashed = self._staged_zip(report.artifact_sha256)
        shutil.copy2(hashed, hashed.with_name("offgrid-portable.zip"))
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("exactly one", str(caught.exception))

    def test_bundle_rejects_an_artifact_named_for_another_digest(self) -> None:
        report, _deployment = self._stage()
        hashed = self._staged_zip(report.artifact_sha256)
        hashed.rename(hashed.with_name(site_provenance.artifact_name("0" * 64)))
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("digest", str(caught.exception))

    def test_bundle_verification_rejects_a_bad_checksum(self) -> None:
        self._stage()
        (self.output / "public" / "SHA256SUMS").write_text(
            "0" * 64 + "  offgrid-portable.zip\n", encoding="utf-8"
        )
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("SHA256SUMS", str(caught.exception))

    def test_staging_checks_the_requested_tag(self) -> None:
        with self.assertRaises(SiteBundleError) as caught:
            self._stage(tag="v9.9.9")
        self.assertIn("does not match", str(caught.exception))
        self.assertFalse(self.output.exists())

    def test_staging_refuses_an_existing_bundle_without_force(self) -> None:
        self.output.mkdir()
        with self.assertRaises(SiteBundleError) as caught:
            self._stage(force=False)
        self.assertIn("--force", str(caught.exception))

    def test_staging_refuses_output_inside_the_site_assets(self) -> None:
        repo = self.root / "repo"
        assets = repo / "public"
        assets.mkdir(parents=True)
        (assets / "keep.txt").write_text("keep", encoding="utf-8")
        (repo / "site-worker.js").write_text(
            "export default {};\n", encoding="utf-8"
        )
        (repo / "deploy.json").write_text(
            json.dumps(
                {
                    "entrypoint": "site-worker.js",
                    "modules": [
                        {"name": "site-worker.js", "path": "./site-worker.js"}
                    ],
                    "assetsDirectory": "./public",
                }
            ),
            encoding="utf-8",
        )
        for output in (assets, assets / "bundle"):
            with self.subTest(output=output):
                with self.assertRaises(SiteBundleError) as caught:
                    self._stage(repo=repo, output=output)
                self.assertIn("site assets", str(caught.exception))
                self.assertEqual(
                    (assets / "keep.txt").read_text(encoding="utf-8"), "keep"
                )

    def test_staging_refuses_output_inside_repository_source(self) -> None:
        repo = self.root / "repo"
        (repo / "public").mkdir(parents=True)
        (repo / "site-worker.js").write_text(
            "export default {};\n", encoding="utf-8"
        )
        (repo / "deploy.json").write_text(
            json.dumps(
                {
                    "entrypoint": "site-worker.js",
                    "modules": [
                        {"name": "site-worker.js", "path": "./site-worker.js"}
                    ],
                    "assetsDirectory": "./public",
                }
            ),
            encoding="utf-8",
        )
        for relative in ("scripts", "ci-badge", "offgrid"):
            source = repo / relative
            source.mkdir()
            marker = source / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            with self.subTest(source=source):
                with self.assertRaises(SiteBundleError) as caught:
                    self._stage(repo=repo, output=source)
                self.assertIn("under build/", str(caught.exception))
                self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

    def test_staging_refuses_a_symlinked_build_root(self) -> None:
        repo = self.root / "repo"
        (repo / "public").mkdir(parents=True)
        (repo / "site-worker.js").write_text(
            "export default {};\n", encoding="utf-8"
        )
        (repo / "deploy.json").write_text(
            json.dumps(
                {
                    "entrypoint": "site-worker.js",
                    "modules": [
                        {"name": "site-worker.js", "path": "./site-worker.js"}
                    ],
                    "assetsDirectory": "./public",
                }
            ),
            encoding="utf-8",
        )
        source = repo / "scripts" / "site-release"
        source.mkdir(parents=True)
        marker = source / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        try:
            (repo / "build").symlink_to(
                repo / "scripts", target_is_directory=True
            )
        except (OSError, NotImplementedError):
            self.skipTest("this platform cannot create directory symlinks")
        with self.assertRaises(SiteBundleError) as caught:
            self._stage(repo=repo, output=repo / "build" / "site-release")
        self.assertIn("symlink", str(caught.exception))
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

    def test_staging_refuses_output_overlapping_the_release_dist(self) -> None:
        for output in (self.dist, self.dist / "bundle"):
            with self.subTest(output=output):
                with self.assertRaises(SiteBundleError) as caught:
                    self._stage(output=output)
                self.assertIn("overlap", str(caught.exception))
                self.assertTrue((self.dist / "offgrid-portable.zip").is_file())

    def test_bundle_rejects_a_checksum_that_does_not_match(self) -> None:
        (self.dist / "SHA256SUMS").write_text(
            "0" * 64 + "  offgrid-portable.zip\n", encoding="utf-8"
        )
        with self.assertRaises(SiteBundleError) as caught:
            self._stage()
        self.assertIn("SHA256SUMS", str(caught.exception))

    def test_bundle_rejects_checksum_entries_with_extra_fields(self) -> None:
        digest = hashlib.sha256(
            (self.dist / "offgrid-portable.zip").read_bytes()
        ).hexdigest()
        (self.dist / "SHA256SUMS").write_text(
            f"{digest} extra  offgrid-portable.zip\n", encoding="utf-8"
        )
        with self.assertRaises(SiteBundleError) as caught:
            self._stage()
        self.assertIn("malformed", str(caught.exception))

    def test_bundle_rejects_uppercase_checksum_digests(self) -> None:
        digest = hashlib.sha256(
            (self.dist / "offgrid-portable.zip").read_bytes()
        ).hexdigest()
        (self.dist / "SHA256SUMS").write_text(
            f"{digest.upper()}  offgrid-portable.zip\n", encoding="utf-8"
        )
        with self.assertRaises(SiteBundleError) as caught:
            self._stage()
        self.assertIn("valid SHA-256", str(caught.exception))

    def test_bundle_rejects_double_checksum_markers(self) -> None:
        digest = hashlib.sha256(
            (self.dist / "offgrid-portable.zip").read_bytes()
        ).hexdigest()
        (self.dist / "SHA256SUMS").write_text(
            f"{digest}  **offgrid-portable.zip\n", encoding="utf-8"
        )
        with self.assertRaises(SiteBundleError) as caught:
            self._stage()
        self.assertIn("exactly one", str(caught.exception))

    def test_bundle_enforces_the_site_upload_limit(self) -> None:
        self._stage()
        (self.output / "public" / "oversized.bin").write_bytes(
            b"x" * (10 * 1024 * 1024 + 1)
        )
        with self.assertRaises(SiteBundleError) as caught:
            verify_bundle(self.output, public_keys=self.keys)
        self.assertIn("upload limit", str(caught.exception))

    def test_bundle_contains_the_deploy_manifest_and_worker(self) -> None:
        self._stage()
        deploy = json.loads((self.output / "deploy.json").read_text(encoding="utf-8"))
        self.assertTrue((self.output / deploy["entrypoint"]).is_file())
        for module in deploy["modules"]:
            self.assertTrue((self.output / module["path"]).is_file())


class PublicUploadBudgetTests(unittest.TestCase):
    def test_public_assets_fit_the_site_upload_budget(self) -> None:
        check_upload_limits(ROOT / "public")


if __name__ == "__main__":
    unittest.main()
