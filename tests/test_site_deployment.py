"""Deployment provenance, the /version contract, and the production check."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, Optional
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import _ed25519, release  # noqa: E402
from offgrid.http_servers import OffGridHTTPServer  # noqa: E402
from scripts import site_provenance, stage_site_release  # noqa: E402
from tests import public_site_archive  # noqa: E402
from scripts.check_site_deployment import (  # noqa: E402
    DeploymentCheckError,
    check_deployment,
    main as check_main,
    verify_bundle_release,
)

ARTIFACT = b"portable release bytes\n"
COMMIT = "a" * 40
DEPLOY_ID = "run-123-1"
DEPLOYED_AT = "2026-11-23T12:34:56Z"
SHORT_CACHE = "public, max-age=300"


def _public_artifact() -> Path:
    return public_site_archive(ROOT)


def _signed_bundle(root: Path) -> Dict[str, Any]:
    """Build a staged bundle that release staging would accept."""
    public = root / "public"
    public.mkdir(parents=True)
    (root / "site-worker.js").write_text(
        "export default { fetch() {} };\n", encoding="utf-8"
    )
    (root / "deploy.json").write_text(
        json.dumps(
            {
                "entrypoint": "site-worker.js",
                "modules": [{"name": "site-worker.js", "path": "./site-worker.js"}],
                "assetsDirectory": "./public",
            }
        ),
        encoding="utf-8",
    )
    seed = bytes(range(32))
    dist_zip = public / site_provenance.STABLE_ARTIFACT
    shutil.copy2(_public_artifact(), dist_zip)
    release.sign_release(dist_zip, seed, output_dir=public)
    digest = hashlib.sha256(dist_zip.read_bytes()).hexdigest()
    hashed = public / site_provenance.artifact_name(digest)
    dist_zip.rename(hashed)
    (public / "SHA256SUMS").write_text(
        f"{digest}  {site_provenance.STABLE_ARTIFACT}\n", encoding="utf-8"
    )
    deployment = site_provenance.build(
        commit=COMMIT,
        artifact_sha256=digest,
        deploy_id=DEPLOY_ID,
        deployed_at=DEPLOYED_AT,
        artifact_size=hashed.stat().st_size,
    )
    (public / site_provenance.DEPLOYMENT_ASSET).write_text(
        json.dumps(deployment), encoding="utf-8"
    )
    public_key = _ed25519.public_key(seed)
    keys = {release.key_id_for_public_key(public_key): public_key.hex()}
    return {
        "root": root,
        "public": public,
        "zip": hashed,
        "digest": digest,
        "deployment": deployment,
        "keys": keys,
    }


def _expected(**overrides: Any) -> Dict[str, Any]:
    values: Dict[str, Any] = {
        "commit": COMMIT,
        "artifact_sha256": hashlib.sha256(ARTIFACT).hexdigest(),
        "artifact_size": len(ARTIFACT),
        "deploy_id": DEPLOY_ID,
        "deployed_at": DEPLOYED_AT,
    }
    values.update(overrides)
    return site_provenance.build(**values)


class ProvenanceTests(unittest.TestCase):
    def test_build_normalises_and_validate_accepts_the_record(self) -> None:
        record = site_provenance.build(
            commit=COMMIT.upper(),
            artifact_sha256=hashlib.sha256(ARTIFACT).hexdigest().upper(),
            artifact_size=len(ARTIFACT),
            deploy_id=DEPLOY_ID,
            deployed_at=DEPLOYED_AT,
        )
        self.assertEqual(record["schema"], site_provenance.SCHEMA)
        self.assertEqual(record["commit"], COMMIT)
        self.assertEqual(record["deployed_at"], DEPLOYED_AT)
        self.assertEqual(site_provenance.validate(record), record)

    def test_compare_rejects_every_mismatched_field(self) -> None:
        expected = _expected()
        for field, value in (
            ("commit", "b" * 40),
            ("artifact_sha256", "c" * 64),
            ("deploy_id", "other-run-1"),
            ("deployed_at", "2026-11-23T12:34:57Z"),
        ):
            with self.subTest(field=field):
                with self.assertRaises(site_provenance.ProvenanceError) as caught:
                    site_provenance.compare(expected, _expected(**{field: value}))
                self.assertIn(field, str(caught.exception))

    def test_malformed_records_are_rejected(self) -> None:
        cases = (
            {"commit": "not-a-sha"},
            {"artifact_sha256": "0" * 63},
            {"deploy_id": ""},
            {"deployed_at": "not a timestamp"},
            {"schema": "wrong"},
        )
        for change in cases:
            with self.subTest(change=change):
                record = _expected()
                record.update(change)
                with self.assertRaises(site_provenance.ProvenanceError):
                    site_provenance.validate(record)

    def test_asset_size_round_trips(self) -> None:
        record = site_provenance.build(
            commit=COMMIT,
            artifact_sha256=hashlib.sha256(ARTIFACT).hexdigest(),
            deploy_id=DEPLOY_ID,
            deployed_at=DEPLOYED_AT,
            artifact_size=len(ARTIFACT),
        )
        self.assertEqual(record["artifact_size"], len(ARTIFACT))
        self.assertEqual(site_provenance.validate(record), record)

    def test_invalid_asset_size_is_rejected(self) -> None:
        base = dict(
            commit=COMMIT,
            artifact_sha256=hashlib.sha256(ARTIFACT).hexdigest(),
            artifact_size=len(ARTIFACT),
            deploy_id=DEPLOY_ID,
            deployed_at=DEPLOYED_AT,
        )
        for value in (0, -1, "three", True):
            with self.subTest(value=value):
                case = dict(base)
                case["artifact_size"] = value
                with self.assertRaises(site_provenance.ProvenanceError):
                    site_provenance.build(**case)

    def test_ci_deploy_id_uses_run_and_attempt(self) -> None:
        with mock.patch.dict(
            "os.environ",
            {"GITHUB_RUN_ID": "123456", "GITHUB_RUN_ATTEMPT": "2"},
            clear=False,
        ):
            self.assertEqual(site_provenance.default_deploy_id(), "123456-2")

    def test_artifact_names_are_content_addressed(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        name = site_provenance.artifact_name(digest)
        self.assertEqual(name, f"offgrid-portable-{digest}.zip")
        self.assertTrue(site_provenance.is_artifact(name))
        self.assertTrue(site_provenance.is_artifact(site_provenance.STABLE_ARTIFACT))
        self.assertFalse(site_provenance.is_artifact("offgrid-portable.zip.sig"))
        with self.assertRaises(site_provenance.ProvenanceError):
            site_provenance.artifact_name("not-a-digest")


class SignedReleaseVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.bundle = _signed_bundle(Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _verify(self) -> Dict[str, Any]:
        return verify_bundle_release(
            self.bundle["root"], public_keys=self.bundle["keys"]
        )

    def test_a_signed_bundle_verifies(self) -> None:
        result = self._verify()
        self.assertEqual(result["deployment"], self.bundle["deployment"])
        self.assertEqual(result["release"]["artifact_sha256"], self.bundle["digest"])
        self.assertTrue(result["release"]["key_id"])
        self.assertTrue(result["release"]["tag"])

    def test_a_tampered_manifest_fails(self) -> None:
        path = self.bundle["public"] / release.MANIFEST_NAME
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["artifact"]["sha256"] = "0" * 64
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            self._verify()
        self.assertIn("bundle verification failed", str(caught.exception))
        self.assertIn("signature", str(caught.exception))

    def test_a_missing_signature_fails(self) -> None:
        (self.bundle["public"] / release.SIGNATURE_NAME).unlink()
        with self.assertRaises(DeploymentCheckError) as caught:
            self._verify()
        self.assertIn("signature", str(caught.exception))

    def test_deployment_digest_must_match_the_signed_manifest(self) -> None:
        path = self.bundle["public"] / site_provenance.DEPLOYMENT_ASSET
        record = json.loads(path.read_text(encoding="utf-8"))
        record["artifact_sha256"] = "0" * 64
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            self._verify()
        self.assertIn("artifact digest does not match the release", str(caught.exception))

    def test_the_default_key_does_not_trust_a_self_signed_bundle(self) -> None:
        with self.assertRaises(DeploymentCheckError) as caught:
            verify_bundle_release(self.bundle["root"])
        self.assertIn("not pinned", str(caught.exception))

    def test_a_forged_public_record_cannot_override_the_verified_record(self) -> None:
        root = self.bundle["root"]
        (root / "public").rename(root / "assets")
        deploy_path = root / "deploy.json"
        deploy = json.loads(deploy_path.read_text(encoding="utf-8"))
        deploy["assetsDirectory"] = "./assets"
        deploy_path.write_text(json.dumps(deploy), encoding="utf-8")
        (root / "public").mkdir()
        forged = dict(self.bundle["deployment"])
        forged["artifact_sha256"] = "d" * 64
        (root / "public" / site_provenance.DEPLOYMENT_ASSET).write_text(
            json.dumps(forged), encoding="utf-8"
        )
        result = self._verify()
        self.assertEqual(result["deployment"], self.bundle["deployment"])
        self.assertEqual(
            result["deployment"]["artifact_sha256"], self.bundle["digest"]
        )

    def test_a_tampered_assets_record_in_a_custom_layout_fails(self) -> None:
        root = self.bundle["root"]
        (root / "public").rename(root / "assets")
        deploy_path = root / "deploy.json"
        deploy = json.loads(deploy_path.read_text(encoding="utf-8"))
        deploy["assetsDirectory"] = "./assets"
        deploy_path.write_text(json.dumps(deploy), encoding="utf-8")
        record_path = root / "assets" / site_provenance.DEPLOYMENT_ASSET
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["artifact_sha256"] = "d" * 64
        record_path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            self._verify()
        self.assertIn("artifact digest does not match the release", str(caught.exception))


class _Handler(BaseHTTPRequestHandler):
    version: Any = None
    artifact: Any = ARTIFACT
    body: Any = ARTIFACT
    version_cache = "no-store"
    cdn_cache = "no-store"
    page_body: Any = None
    checksums_body: Any = None
    page_cache = "no-store"
    page_cdn_cache = "no-store"
    manifest_cache = "no-store"
    manifest_cdn_cache = "no-store"
    redirect = True
    redirect_target = ""
    artifact_cache = SHORT_CACHE
    artifact_cdn_cache = SHORT_CACHE
    artifact_content_type = "application/zip"
    artifact_etag_header: Optional[str] = None
    artifact_content_length: Optional[int] = None
    artifact_include_content_length = True
    head_status = 0
    stable_head_status = 0
    requests: list[tuple[str, str]] = []

    def _send(
        self,
        body: bytes,
        content_type: str,
        extra: Optional[Dict[str, str]] = None,
        status: int = 200,
    ) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _digest(self) -> str:
        return hashlib.sha256(self.artifact).hexdigest()

    def _artifact_path(self) -> str:
        return "/" + site_provenance.artifact_name(self._digest())

    def _page(self) -> bytes:
        if self.page_body is not None:
            return self.page_body
        digest = self._digest()
        href = self._artifact_path()
        return (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f'<a class="button" href="{href}" download data-release-download>One</a>'
            f'<a class="button" href="{href}" download data-release-download>Two</a>'
            f'<a class="button" href="{href}" download data-release-download>Three</a>'
        ).encode("utf-8")

    def _checksums(self) -> bytes:
        if self.checksums_body is not None:
            return self.checksums_body
        return f"{self._digest()}  offgrid-portable.zip\n".encode("utf-8")

    def do_GET(self) -> None:  # noqa: N802
        self.requests.append((self.command, self.path))
        if (
            self.command == "HEAD"
            and self.head_status
            and self.path == self._artifact_path()
        ):
            self._send(
                b"",
                "text/plain; charset=utf-8",
                status=self.head_status,
            )
            return
        if (
            self.command == "HEAD"
            and self.stable_head_status
            and self.path == "/offgrid-portable.zip"
        ):
            self._send(
                b"",
                "text/plain; charset=utf-8",
                status=self.stable_head_status,
            )
            return
        if self.path == "/":
            self._send(
                self._page(),
                "text/html; charset=utf-8",
                {
                    "cache-control": self.page_cache,
                    "cdn-cache-control": self.page_cdn_cache,
                },
            )
            return
        if self.path == "/SHA256SUMS":
            self._send(
                self._checksums(),
                "text/plain; charset=utf-8",
                {
                    "cache-control": self.manifest_cache,
                    "cdn-cache-control": self.manifest_cdn_cache,
                },
            )
            return
        if self.path == "/version":
            if self.version is None:
                self.send_error(404)
                return
            self._send(
                json.dumps(self.version).encode("utf-8"),
                "application/json; charset=utf-8",
                {
                    "cache-control": self.version_cache,
                    "cdn-cache-control": self.cdn_cache,
                },
            )
            return
        if self.path == "/offgrid-portable.zip":
            if not self.redirect:
                self._send(
                    self.body,
                    "application/zip",
                    {
                        "cache-control": "public, max-age=300",
                        "cdn-cache-control": "public, max-age=300",
                    },
                )
                return
            self._send(
                b"",
                "text/plain; charset=utf-8",
                {
                    "location": self.redirect_target or self._artifact_path(),
                    "cache-control": "no-store",
                    "cdn-cache-control": "no-store",
                },
                status=307,
            )
            return
        if self.path == self._artifact_path():
            extra = {
                "cache-control": self.artifact_cache,
                "cdn-cache-control": self.artifact_cdn_cache,
            }
            if self.artifact_include_content_length:
                extra["content-length"] = str(
                    len(self.body)
                    if self.artifact_content_length is None
                    else self.artifact_content_length
                )
            if self.artifact_etag_header is not None:
                extra["etag"] = self.artifact_etag_header
            self._send(
                self.body,
                self.artifact_content_type,
                extra,
            )
            return
        self.send_error(404)

    do_HEAD = do_GET

    def log_message(self, *_args: Any) -> None:
        pass


class ProductionCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        _Handler.version = _expected()
        _Handler.artifact = ARTIFACT
        _Handler.body = ARTIFACT
        _Handler.version_cache = "no-store"
        _Handler.cdn_cache = "no-store"
        _Handler.page_body = None
        _Handler.checksums_body = None
        _Handler.page_cache = "no-store"
        _Handler.page_cdn_cache = "no-store"
        _Handler.manifest_cache = "no-store"
        _Handler.manifest_cdn_cache = "no-store"
        _Handler.redirect = True
        _Handler.redirect_target = ""
        _Handler.artifact_cache = SHORT_CACHE
        _Handler.artifact_cdn_cache = SHORT_CACHE
        _Handler.artifact_content_type = "application/zip"
        _Handler.artifact_etag_header = None
        _Handler.artifact_content_length = None
        _Handler.artifact_include_content_length = True
        _Handler.head_status = 0
        _Handler.stable_head_status = 0
        _Handler.requests = []
        self.server = OffGridHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _hashed_url(self) -> str:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        return f"{self.base}/{site_provenance.artifact_name(digest)}"

    def _artifact_requests(self, method: str) -> list[tuple[str, str]]:
        path = "/" + site_provenance.artifact_name(
            hashlib.sha256(_Handler.artifact).hexdigest()
        )
        return [
            item
            for item in _Handler.requests
            if item == (method, path)
        ]

    def test_matching_production_provenance_and_artifact_pass(self) -> None:
        result = check_deployment(self.base, _expected())
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"]["commit"], COMMIT)
        self.assertEqual(result["artifact_url"], self._hashed_url())

    def test_head_is_availability_only_and_get_verifies_the_bytes(self) -> None:
        expected = _expected()
        _Handler.version = expected
        _Handler.artifact_etag_header = f'"{"a" * 32}"'
        _Handler.artifact_content_length = len(ARTIFACT)
        result = check_deployment(self.base, expected)
        self.assertEqual(len(self._artifact_requests("HEAD")), 1)
        self.assertEqual(len(self._artifact_requests("GET")), 1)

    def test_head_size_does_not_replace_the_body_check(self) -> None:
        expected = _expected()
        _Handler.version = expected
        _Handler.artifact_content_length = len(ARTIFACT) + 1
        result = check_deployment(self.base, expected)
        self.assertEqual(len(self._artifact_requests("GET")), 1)

    def test_matching_head_metadata_cannot_hide_corrupt_bytes(self) -> None:
        corrupt = bytearray(ARTIFACT)
        corrupt[-1] ^= 0xFF
        expected = _expected()
        _Handler.version = expected
        _Handler.body = bytes(corrupt)
        _Handler.artifact_etag_header = f'"{"a" * 32}"'
        _Handler.artifact_content_length = len(corrupt)
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, expected)
        self.assertIn("artifact SHA-256", str(caught.exception))
        self.assertEqual(len(self._artifact_requests("GET")), 1)

    def test_a_failed_artifact_head_fails_without_a_body_fallback(self) -> None:
        expected = _expected()
        _Handler.version = expected
        for status in (405, 500, 503):
            with self.subTest(status=status):
                _Handler.head_status = status
                _Handler.requests = []
                with self.assertRaises(DeploymentCheckError) as caught:
                    check_deployment(self.base, expected)
                self.assertIn(f"HEAD returned HTTP {status}", str(caught.exception))
                self.assertEqual(self._artifact_requests("GET"), [])

    def test_a_broken_stable_head_fails_before_the_artifact_head(self) -> None:
        expected = _expected()
        _Handler.version = expected
        _Handler.stable_head_status = 503
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, expected)
        self.assertIn("HEAD expected a 307 redirect", str(caught.exception))
        self.assertEqual(self._artifact_requests("HEAD"), [])

    def test_the_real_5_mib_archive_is_downloaded_and_hashed(self) -> None:
        archive = _public_artifact()
        data = archive.read_bytes()
        self.assertGreater(len(data), 5 * 1024 * 1024)
        digest = hashlib.sha256(data).hexdigest()
        expected = _expected(
            artifact_sha256=digest,
            artifact_size=len(data),
        )
        _Handler.version = expected
        _Handler.artifact = data
        _Handler.body = data
        result = check_deployment(self.base, expected)
        self.assertEqual(len(self._artifact_requests("GET")), 1)

    def test_a_provenance_mismatch_fails(self) -> None:
        cases = {
            "commit": _expected(commit="b" * 40),
            "deploy_id": _expected(deploy_id="other-run-1"),
            "deployed_at": _expected(deployed_at="2026-11-23T12:34:57Z"),
        }
        for field, live in cases.items():
            with self.subTest(field=field):
                _Handler.version = live
                with self.assertRaises(DeploymentCheckError) as caught:
                    check_deployment(self.base, _expected())
                self.assertIn(field, str(caught.exception))

    def test_a_live_artifact_mismatch_fails(self) -> None:
        corrupt = bytearray(ARTIFACT)
        corrupt[0] ^= 0xFF
        _Handler.body = bytes(corrupt)
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("artifact SHA-256", str(caught.exception))

    def test_the_stable_download_must_redirect_to_the_hashed_artifact(self) -> None:
        _Handler.redirect = False
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("redirect", str(caught.exception))

    def test_a_redirect_to_another_artifact_fails(self) -> None:
        _Handler.redirect_target = "/offgrid-portable-" + ("0" * 64) + ".zip"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("expected", str(caught.exception))

    def test_the_hashed_artifact_must_not_be_immutable(self) -> None:
        _Handler.artifact_cache = "public, max-age=300, immutable"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("immutable", str(caught.exception))

    def test_the_hashed_artifact_cache_must_be_bounded(self) -> None:
        _Handler.artifact_cache = "public, max-age=301"
        _Handler.artifact_cdn_cache = "public, max-age=301"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("at most", str(caught.exception))

    def test_the_artifact_edge_cache_must_also_be_bounded(self) -> None:
        _Handler.artifact_cache = "public, max-age=300, s-maxage=31536000"
        _Handler.artifact_cdn_cache = "public, max-age=300, s-maxage=31536000"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("at most", str(caught.exception))

    def test_the_artifact_may_use_no_store(self) -> None:
        _Handler.artifact_cache = "no-store"
        _Handler.artifact_cdn_cache = "no-store"
        self.assertTrue(check_deployment(self.base, _expected())["ok"])

    def test_duplicate_page_attributes_are_rejected(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        good = f'<a href="{href}" data-release-download>x</a>'
        _Handler.page_body = (
            f'<code data-release-digest>{digest}</code>'
            f'{good}{good}{good}'
            f'<a href="/offgrid-portable.zip" href="{href}" '
            'data-release-download>ambiguous</a>'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("duplicate HTML attribute", str(caught.exception))

    def test_the_page_digest_must_match_the_signed_artifact(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{"0" * 64}</code>'
            f'<a href="{href}" data-release-download>x</a>'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("page digest", str(caught.exception))

    def test_every_marked_page_link_must_be_digest_bound(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        good = f'<a href="{href}" data-release-download>current</a>'
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f'{good}{good}'
            '<a href="/offgrid-portable.zip" data-release-download>old</a>'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("resolves to", str(caught.exception))

    def test_the_page_must_not_keep_a_stable_download_link(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        good = f'<a href="{href}" data-release-download>x</a>'
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f'{good}{good}{good}'
            '<a href="/offgrid-portable.zip">old</a>'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("unmarked download", str(caught.exception))

    def test_an_unmarked_old_digest_download_is_rejected(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        good = f'<a href="{href}" data-release-download>x</a>'
        old_digest = "0" * 64
        old = f'<a href="/offgrid-portable-{old_digest}.zip">old</a>'
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f'{good}{good}{good}{old}'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("unmarked download", str(caught.exception))

    def test_an_unquoted_old_digest_download_is_rejected(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        good = f'<a href="{href}" data-release-download>x</a>'
        old_digest = "0" * 64
        old = f"<a href=/offgrid-portable-{old_digest}.zip>old</a>"
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f"{good}{good}{good}{old}"
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("unmarked download", str(caught.exception))

    def test_the_page_must_have_all_three_marked_downloads(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        href = f"/{site_provenance.artifact_name(digest)}"
        _Handler.page_body = (
            f'<code class="release-digest" data-release-digest>{digest}</code>'
            f'<a href="{href}" data-release-download>only</a>'
        ).encode("utf-8")
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("expected at least 3 marked", str(caught.exception))

    def test_the_page_must_not_be_cacheable(self) -> None:
        _Handler.page_cache = "public, max-age=300"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("no-store", str(caught.exception))

    def test_the_checksum_file_must_match_the_signed_artifact(self) -> None:
        _Handler.checksums_body = f"{'0' * 64}  offgrid-portable.zip\n".encode()
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("SHA256SUMS", str(caught.exception))

    def test_the_checksum_file_must_name_one_artifact(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        _Handler.checksums_body = (
            f"{digest}  offgrid-portable.zip\n"
            f"{digest}  offgrid-portable.zip\n"
        ).encode()
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("exactly one", str(caught.exception))

    def test_a_checksum_entry_with_extra_fields_is_rejected(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        _Handler.checksums_body = (
            f"{digest}  offgrid-portable.zip extra\n"
        ).encode()
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("malformed", str(caught.exception))

    def test_a_checksum_entry_with_two_markers_is_rejected(self) -> None:
        digest = hashlib.sha256(ARTIFACT).hexdigest()
        _Handler.checksums_body = (
            f"{digest}  **offgrid-portable.zip\n"
        ).encode()
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("exactly one", str(caught.exception))

    def test_the_checksum_file_must_not_be_cacheable(self) -> None:
        _Handler.manifest_cache = "public, max-age=300"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("no-store", str(caught.exception))

    def test_a_no_storeish_directive_is_not_no_store(self) -> None:
        _Handler.manifest_cache = "public, max-age=300, no-storeish"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("no-store", str(caught.exception))

    def test_version_must_not_be_cacheable(self) -> None:
        _Handler.version_cache = "public, max-age=300"
        _Handler.cdn_cache = "public, max-age=300"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("no-store", str(caught.exception))

    def test_version_must_not_be_cacheable_by_the_cdn(self) -> None:
        _Handler.version_cache = "no-store"
        _Handler.cdn_cache = "public, max-age=300"
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("cdn-cache-control", str(caught.exception))

    def test_a_missing_version_endpoint_fails(self) -> None:
        _Handler.version = None
        with self.assertRaises(DeploymentCheckError) as caught:
            check_deployment(self.base, _expected())
        self.assertIn("HTTP 404", str(caught.exception))

    def test_cli_verifies_the_signed_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            bundle = _signed_bundle(Path(temp))
            zip_bytes = bundle["zip"].read_bytes()
            _Handler.version = bundle["deployment"]
            _Handler.artifact = zip_bytes
            _Handler.body = zip_bytes
            output = io.StringIO()
            with mock.patch.object(
                stage_site_release.release,
                "PINNED_PUBLIC_KEYS",
                bundle["keys"],
            ), contextlib.redirect_stdout(output):
                status = check_main(
                    [
                        "--url",
                        self.base,
                        "--bundle",
                        str(bundle["root"]),
                        "--json",
                    ]
                )
        self.assertEqual(status, 0, output.getvalue())
        report = json.loads(output.getvalue())
        self.assertTrue(report["ok"])
        self.assertTrue(report["release_verified"])
        self.assertEqual(report["release"]["artifact_sha256"], bundle["digest"])
        self.assertEqual(
            report["version"]["artifact_sha256"],
            report["release"]["artifact_sha256"],
        )

    def test_cli_rejects_provenance_that_disagrees_with_the_signature(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            bundle = _signed_bundle(Path(temp))
            path = bundle["public"] / site_provenance.DEPLOYMENT_ASSET
            record = json.loads(path.read_text(encoding="utf-8"))
            record["artifact_sha256"] = "0" * 64
            path.write_text(json.dumps(record), encoding="utf-8")
            errors = io.StringIO()
            with mock.patch.object(
                stage_site_release.release,
                "PINNED_PUBLIC_KEYS",
                bundle["keys"],
            ), contextlib.redirect_stderr(errors):
                status = check_main(
                    ["--url", self.base, "--bundle", str(bundle["root"])]
                )
        self.assertEqual(status, 1)
        self.assertIn("artifact digest does not match the release", errors.getvalue())


class SiteVersionContractTests(unittest.TestCase):
    def test_version_route_and_fail_closed_contract(self) -> None:
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        for marker in (
            'path === "/version"',
            'VERSION_ASSET = "/deployment.json"',
            "DEPLOYMENT_SCHEMA",
            "deploymentVersion(env, url)",
            "env.ASSETS.fetch",
            '"application/json; charset=utf-8"',
            "status: 503",
        ):
            self.assertIn(marker, worker)
        self.assertLess(
            worker.index('path === "/version"'),
            worker.index("new Request(request, { signal: AbortSignal.timeout"),
        )
        self.assertIn("request.method === \"HEAD\" ? null", worker)
        self.assertIn("canonicalTimestamp(data.deployed_at)", worker)

    @unittest.skipUnless(shutil.which("node"), "needs node for a Worker runtime check")
    def test_the_version_route_runs_and_rejects_malformed_provenance(self) -> None:
        completed = subprocess.run(
            [
                shutil.which("node") or "node",
                str(ROOT / "tests" / "site_worker_runtime.mjs"),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_the_page_digest_is_never_served_from_a_cache(self) -> None:
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        self.assertNotIn("globalThis.caches", worker)
        self.assertNotIn("cache.put(", worker)
        self.assertNotIn("digestCache", worker)
        start = worker.index("const HTML_HEADERS")
        html_headers = worker[start : worker.index("};", start)]
        self.assertIn('"cache-control": "no-store"', html_headers)
        self.assertIn('"cdn-cache-control": "no-store"', html_headers)
        digest_route = worker[
            worker.index("path === DIGEST_ASSET") : worker.index(
                "path === STABLE_DOWNLOAD"
            )
        ]
        self.assertIn('headers.set("cache-control", "no-store")', digest_route)
        self.assertIn(
            "signal: AbortSignal.timeout(ASSET_TIMEOUT_MS)", digest_route
        )
        page_route = worker[worker.index('path === "/" ||') :]
        self.assertIn(
            "const artifact = await verifiedRelease(request, env, url, failure);",
            page_route,
        )
        self.assertIn("withRelease(page, artifact)", page_route)
        self.assertIn("RELEASE_DOWNLOAD_TOKEN", worker)

    def test_the_download_is_content_addressed(self) -> None:
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        for marker in (
            'STABLE_DOWNLOAD = "/offgrid-portable.zip"',
            "ARTIFACT_RE",
            "artifactName(digest)",
            "verifiedRelease(request, env, url, failure)",
            "status: 307",
            "downloadUnavailable",
            "releaseChanged",
            "Release changed",
            '"content-disposition"',
            "ARTIFACT_CACHE_SECONDS",
            "location: `/${artifact.name}`",
        ):
            self.assertIn(marker, worker)
        # The stable name and digest name must be resolved before the generic
        # asset fallback, or a missing file would skip the redirect.
        static_fetch = "new Request(request, { signal: AbortSignal.timeout"
        self.assertLess(
            worker.index("path === STABLE_DOWNLOAD"),
            worker.index(static_fetch),
        )
        self.assertLess(
            worker.index("ARTIFACT_RE.test(path)"),
            worker.index(static_fetch),
        )


if __name__ == "__main__":
    unittest.main()
