"""The release the website links to is built, checked and published by CI."""

import hashlib
import importlib.util
import re
import unittest

from pathlib import Path

from offgrid import __version__
from offgrid.install_manifest import verify_zip

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
PYPROJECT = ROOT / "pyproject.toml"
GUARD = ROOT / "scripts" / "check_release_version.py"
ASSET = "offgrid-portable.zip"
RELEASE_DIGEST_TOKEN = "__OFFGRID_RELEASE_DIGEST__"
RELEASE_DOWNLOAD_TOKEN = "__OFFGRID_RELEASE_DOWNLOAD__"
MANIFEST = "offgrid-release.json"
SIGNATURE = "offgrid-release.json.sig"


def _load_guard():
    spec = importlib.util.spec_from_file_location("check_release_version", GUARD)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {GUARD}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReleaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_the_asset_is_built_by_the_repository_builder(self):
        self.assertIn("offgrid.cli distribute", self.workflow)
        self.assertIn(f"--build dist/{ASSET}", self.workflow)
        self.assertIn("contents: write", self.workflow)

    def test_the_asset_is_checked_and_attached(self):
        self.assertIn("unzip -t", self.workflow)
        self.assertIn("gh release create", self.workflow)
        self.assertIn("gh release upload", self.workflow)
        for launcher in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat"):
            self.assertIn(f'"{launcher}"', self.workflow)
        self.assertIn(MANIFEST, self.workflow)
        self.assertIn(SIGNATURE, self.workflow)

    def test_the_release_uses_a_commit_derived_epoch_and_double_builds(self):
        self.assertIn("--print-epoch", self.workflow)
        self.assertIn('>> "$GITHUB_ENV"', self.workflow)
        self.assertIn(
            "scripts/reproducible_portable.py",
            self.workflow,
        )
        self.assertIn("--expected-zip dist/offgrid-portable.zip", self.workflow)
        self.assertLess(
            self.workflow.index("--print-epoch"),
            self.workflow.index("offgrid.cli distribute"),
        )
        self.assertLess(
            self.workflow.index("scripts/reproducible_portable.py"),
            self.workflow.index("scripts/repackage_portable.py"),
        )
        self.assertLess(
            self.workflow.index("scripts/repackage_portable.py"),
            self.workflow.index("scripts/sign_release.py"),
        )

    def test_the_signed_asset_is_deflated_before_signing(self):
        self.assertIn("scripts/repackage_portable.py", self.workflow)
        self.assertIn("dist/offgrid-portable-deflated.zip", self.workflow)
        self.assertIn(
            "mv dist/offgrid-portable-deflated.zip dist/offgrid-portable.zip",
            self.workflow,
        )
        self.assertLess(
            self.workflow.index("--expected-zip dist/offgrid-portable.zip"),
            self.workflow.index("scripts/sign_release.py"),
        )

    def test_the_release_verifies_the_install_manifest(self):
        self.assertIn("verify_zip", self.workflow)
        self.assertIn("install manifest verification failed", self.workflow)
        self.assertIn("install manifest verified", self.workflow)
        self.assertLess(
            self.workflow.index("unzip -t"),
            self.workflow.index("verify_zip"),
        )
        self.assertLess(
            self.workflow.index("verify_zip"),
            self.workflow.index("> SHA256SUMS"),
        )

    def test_the_publish_step_confirms_what_it_attached(self):
        # `gh release view` has no `isLatest` field: asking for it fails the job
        # after the upload, so the check stays on fields that exist.
        self.assertNotIn("isLatest", self.workflow)
        self.assertIn(
            f"for asset in {ASSET} SHA256SUMS {MANIFEST} {SIGNATURE}; do",
            self.workflow,
        )
        self.assertIn("has no $asset attached", self.workflow)

    def test_the_release_requires_a_pinned_signature_before_uploading(self):
        self.assertIn("scripts/sign_release.py", self.workflow)
        self.assertIn("OFFGRID_RELEASE_KEY", self.workflow)
        self.assertIn("scripts/verify_release.py", self.workflow)
        self.assertIn("refusing to publish an unsigned release", self.workflow)
        self.assertLess(
            self.workflow.index("scripts/sign_release.py"),
            self.workflow.index("scripts/verify_release.py"),
        )
        self.assertLess(
            self.workflow.index("scripts/verify_release.py"),
            self.workflow.index("gh release create"),
        )
        self.assertLess(
            self.workflow.index("scripts/sign_release.py"),
            self.workflow.index("> SHA256SUMS"),
        )

    def test_the_checksum_file_is_written_and_checked(self):
        self.assertIn(f"sha256sum {ASSET} > SHA256SUMS", self.workflow)
        self.assertIn("sha256sum --check --strict SHA256SUMS", self.workflow)
        # All release files travel together, so the checksum and signature
        # cannot describe another build than the download.
        for asset in (ASSET, "SHA256SUMS", MANIFEST, SIGNATURE):
            self.assertIn(f"dist/{asset}", self.workflow)
        self.assertLess(
            self.workflow.index("> SHA256SUMS"),
            self.workflow.index("gh release create"),
        )

    def test_the_readme_says_how_to_check_a_download(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("SHA256SUMS", readme)
        self.assertIn("sha256sum -c SHA256SUMS", readme)
        # Windows ships neither sha256sum nor shasum, so its check has to be a
        # command that fails rather than a hash to compare by eye.
        self.assertIn("Get-FileHash", readme)
        self.assertIn("Select-String", readme)
        self.assertIn("throw 'SHA-256 mismatch'", readme)

    def test_the_website_links_the_archive_it_serves(self):
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page.count(f'href="{RELEASE_DOWNLOAD_TOKEN}"'), 3)
        self.assertNotIn(f'href="/{ASSET}"', page)
        site_zips = sorted((ROOT / "public").glob("offgrid-portable-*.zip"))
        self.assertEqual(len(site_zips), 1, "one content-addressed site ZIP")
        digest = hashlib.sha256(site_zips[0].read_bytes()).hexdigest()
        self.assertEqual(site_zips[0].name, f"offgrid-portable-{digest}.zip")
        self.assertFalse((ROOT / "public" / ASSET).exists(), "no stable-name copy")
        self.assertTrue((ROOT / "public" / "SHA256SUMS").is_file(), "SHA256SUMS")

    def test_the_site_archive_fits_the_upload_limit(self):
        # The Sites uploader rejects a file over 10 MiB.  The portable builder
        # stores members uncompressed, so the site copy is repackaged with
        # deflate; the contents and install manifest must stay identical.
        site_zips = sorted((ROOT / "public").glob("offgrid-portable-*.zip"))
        self.assertEqual(len(site_zips), 1, "one content-addressed site ZIP")
        site_zip = site_zips[0]
        self.assertLessEqual(
            site_zip.stat().st_size,
            10 * 1024 * 1024,
            "the Sites uploader rejects site files over 10 MiB",
        )
        report = verify_zip(site_zip)
        self.assertTrue(report.ok, "\n".join(report.errors))
        digest = hashlib.sha256(site_zip.read_bytes()).hexdigest()
        self.assertEqual(site_zip.name, f"offgrid-portable-{digest}.zip")
        checksums = (ROOT / "public" / "SHA256SUMS").read_text(
            encoding="utf-8"
        )
        self.assertIn(f"{digest}  {ASSET}", checksums)

    def test_the_version_is_declared_once(self):
        pyproject = PYPROJECT.read_text(encoding="utf-8")
        self.assertIn('dynamic = ["version"]', pyproject)
        self.assertIn('version = { attr = "offgrid.__version__" }', pyproject)
        self.assertEqual(_load_guard().package_version(), __version__)

    def test_a_tag_becomes_a_release_only_when_it_matches_the_version(self):
        guard = _load_guard()
        self.assertEqual(guard.problem(f"v{__version__}", __version__), "")
        self.assertEqual(guard.problem(__version__, __version__), "")
        message = guard.problem("v9.9.9", __version__)
        self.assertIn("__version__", message)
        self.assertEqual(guard.main(["v9.9.9"]), 1)

    def test_the_workflow_checks_the_tag_before_it_builds(self):
        self.assertIn('check_release_version.py "$TAG"', self.workflow)
        self.assertLess(
            self.workflow.index("check_release_version.py"),
            self.workflow.index("offgrid.cli distribute"),
        )

    def test_the_release_tag_is_signed_and_verified_before_the_build(self):
        self.assertIn("ref: ${{ inputs.tag || github.ref }}", self.workflow)
        self.assertIn('scripts/verify_release_tag.py "$TAG"', self.workflow)
        self.assertIn('--base-ref "$BASE_REF"', self.workflow)
        self.assertIn(
            '"+refs/heads/${BASE_BRANCH}:refs/remotes/origin/${BASE_BRANCH}"',
            self.workflow,
        )
        self.assertIn("GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}", self.workflow)
        self.assertLess(
            self.workflow.index("scripts/verify_release_tag.py"),
            self.workflow.index("check_release_version.py"),
        )
        self.assertLess(
            self.workflow.index("scripts/verify_release_tag.py"),
            self.workflow.index("offgrid.cli distribute"),
        )

    def test_the_signed_artifact_is_staged_and_uploaded_without_a_deploy(self):
        self.assertIn("scripts/stage_site_release.py", self.workflow)
        self.assertIn("--output build/site-release", self.workflow)
        self.assertIn('--commit "$(git rev-parse HEAD)"', self.workflow)
        self.assertIn("--deploy-id", self.workflow)
        self.assertIn("--deployed-at", self.workflow)
        self.assertIn("DEPLOY_ID: ${{ github.run_id }}-${{ github.run_attempt }}", self.workflow)
        self.assertIn("actions/upload-artifact@v4", self.workflow)
        self.assertIn("name: offgrid-site-release", self.workflow)
        self.assertIn("path: build/site-release", self.workflow)
        self.assertIn("if-no-files-found: error", self.workflow)
        self.assertIn("Stop before the production site deploy", self.workflow)
        self.assertIn("intentionally does not deploy the site to production", self.workflow)
        self.assertIn("scripts/check_site_deployment.py", self.workflow)
        stage = self.workflow.index("scripts/stage_site_release.py")
        publish = self.workflow.index("gh release create")
        upload = self.workflow.index("actions/upload-artifact@v4")
        self.assertLess(stage, publish)
        self.assertLess(publish, upload)
        self.assertNotIn("sites_deploy", self.workflow)
        self.assertNotIn("wrangler deploy", self.workflow)

    def test_the_release_docs_require_a_signed_tag_and_manual_site_deploy(self):
        docs = (ROOT / "docs" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for text in ("git tag -s", "git tag -v", "site-release", "annotated"):
            self.assertIn(text, docs)
        self.assertIn("does **not** run a production site deploy", docs)
        self.assertIn("Deploy the site bundle", docs)
        self.assertIn("annotated and signed", readme)
        self.assertIn("offgrid-site-release", readme)
        self.assertIn("stops before a production site deploy", readme)
        self.assertIn("/version", readme)
        self.assertIn("check_site_deployment.py", readme)
        self.assertIn("deployment.json", docs)
        self.assertIn("check_site_deployment.py", docs)
        self.assertNotIn("git tag -a ", docs)

    def test_the_site_serves_the_archive_it_links(self):
        # The download must keep working even when the GitHub release is stale
        # or rate-limited. The digest is read from the same public asset.
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        deploy = (ROOT / "deploy.json").read_text(encoding="utf-8")
        self.assertNotIn("site-archive", worker + deploy)
        self.assertIn("/SHA256SUMS", worker)
        self.assertIn("env.ASSETS", worker)
        self.assertIn("artifactName(digest)", worker)
        self.assertIn("status: 307", worker)
        site_zips = sorted((ROOT / "public").glob("offgrid-portable-*.zip"))
        self.assertEqual(len(site_zips), 1, "one content-addressed site ZIP")
        self.assertFalse((ROOT / "public" / ASSET).exists())

    def test_the_website_shows_the_digest_of_the_file_it_serves(self):
        # Read from the release at request time, so the page cannot show a
        # digest that belongs to a different build than the download button.
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("data-release-digest", page)
        self.assertIn(RELEASE_DIGEST_TOKEN, page)
        self.assertEqual(page.count("data-release-download"), 3)
        self.assertEqual(page.count(RELEASE_DOWNLOAD_TOKEN), 3)
        self.assertIn("sha256sum -c SHA256SUMS", page)
        self.assertIn("Get-FileHash", page)
        self.assertIn("throw 'SHA-256 mismatch'", page)

    def test_the_digest_can_be_copied_without_selecting_it(self):
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "public" / "copy.js").read_text(encoding="utf-8")
        minified = (ROOT / "public" / "copy.min.js").read_text(encoding="utf-8")
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        self.assertIn("data-copy-digest", page)
        self.assertIn('/styles.min.css', page)
        self.assertIn('src="/copy.min.js" defer fetchpriority="low"', page)
        self.assertLess(page.index("copy.min.js"), page.index("</head>"))
        self.assertLess(len(minified), len(script))
        for marker in ("navigator.clipboard.writeText", "selectNodeContents", "[0-9a-f]{64}"):
            self.assertIn(marker, minified)
        self.assertIn("navigator.clipboard.writeText", script)
        # Only that one same-origin file may run, and never inline code.
        self.assertIn("script-src 'self'", worker)
        self.assertNotIn("unsafe-inline", worker)
        # A missing clipboard selects the digest instead of doing nothing.
        self.assertIn("selectNodeContents", script)
        # The button must not offer to copy the placeholder token.
        self.assertIn("[0-9a-f]{64}", script)
        self.assertIn("RELEASE_DIGEST_TOKEN", worker)
        self.assertIn("DIGEST_ASSET", worker)
        self.assertIn("env.ASSETS", worker)
        self.assertIn("/SHA256SUMS", worker)
        self.assertIn("AbortSignal.timeout", worker)
        # The injection has to happen before the page is returned.
        self.assertLess(
            worker.index("verifiedRelease(request, env, url, failure)"),
            worker.index("withRelease(page, artifact)"),
        )
        self.assertIn("RELEASE_DOWNLOAD_TOKEN", worker)

    def test_static_assets_are_cached_but_the_digest_is_not(self):
        worker = (ROOT / "site-worker.js").read_text(encoding="utf-8")
        # Static assets keep the five-minute edge cache.
        self.assertIn('headers.set("cache-control", "public, max-age=300")', worker)
        self.assertIn("ASSET_CACHE_SECONDS = 300", worker)
        self.assertIn("cdn-cache-control", worker)
        # The page renders the artifact digest, so a stored page would keep
        # advertising the previous release after a deploy.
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
        self.assertNotIn("globalThis.caches", worker)
        self.assertNotIn("cache.put(", worker)
        self.assertNotIn("cache.match(", worker)
        self.assertNotIn("CACHE_VERSION", worker)
        self.assertNotIn("ctx.waitUntil", worker)
        self.assertNotIn("digestCache", worker)
        # A cache failure cannot hide the digest, because there is no cache.
        self.assertIn("withRelease(page, artifact)", worker)


if __name__ == "__main__":
    unittest.main()
