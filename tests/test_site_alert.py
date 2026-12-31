"""Tests for the single post-deploy site health alert."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, Optional

from offgrid.http_servers import OffGridHTTPServer
from scripts.alert_site_health import check_site_health, main as alert_main

DIGEST = "a" * 64


class _Handler(BaseHTTPRequestHandler):
    version_digest = DIGEST
    page_status = 200
    page_digest = DIGEST
    page_link_digest = DIGEST
    page_body_override: Optional[bytes] = None
    page_reason = ""
    stable_status = 307
    stable_head_status: Optional[int] = None
    stable_path = ""
    stable_reason = ""
    stable_body = b""
    manifest_status = 200
    manifest_digest = DIGEST
    artifact_status = 200
    artifact_get_status: Optional[int] = None
    artifact_size_header = "3"
    artifact_head_omits_size = False
    artifact_content_type = "application/zip"
    stable_omit_location = False
    version_size: Optional[int] = 3
    requests: list[str] = []

    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra: Optional[Dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self.requests.append(self.path)
        if self.path == "/version":
            payload = {"artifact_sha256": self.version_digest}
            if self.version_size is not None:
                payload["artifact_size"] = self.version_size
            self._send(
                200,
                json.dumps(payload).encode(),
                "application/json; charset=utf-8",
            )
            return
        if self.path == "/":
            extra = {"cache-control": "no-store"}
            if self.page_reason:
                extra["x-offgrid-reason"] = self.page_reason
            body = self.page_body_override or (
                f'<code data-release-digest>{self.page_digest}</code>'
                + "".join(
                    f'<a href="/offgrid-portable-{self.page_link_digest}.zip" '
                    "data-release-download>download</a>"
                    for _ in range(3)
                )
            ).encode()
            self._send(
                self.page_status,
                body,
                "text/html; charset=utf-8",
                extra,
            )
            return
        if self.path == "/offgrid-portable.zip":
            extra = {}
            if not self.stable_omit_location:
                extra["location"] = (
                    self.stable_path or f"/offgrid-portable-{DIGEST}.zip"
                )
            if self.stable_reason:
                extra["x-offgrid-reason"] = self.stable_reason
            status = self.stable_status
            if self.command == "HEAD" and self.stable_head_status is not None:
                status = self.stable_head_status
            self._send(
                status,
                self.stable_body,
                "text/plain; charset=utf-8",
                extra,
            )
            return
        if self.path == "/SHA256SUMS":
            body = f"{self.manifest_digest}  offgrid-portable.zip\n".encode()
            self._send(
                self.manifest_status,
                body,
                "text/plain; charset=utf-8",
            )
            return
        if self.path == f"/offgrid-portable-{self.version_digest}.zip":
            extra = {}
            if self.artifact_size_header and not (
                self.command == "HEAD" and self.artifact_head_omits_size
            ):
                extra["content-length"] = self.artifact_size_header
            status = self.artifact_status
            if self.command == "GET" and self.artifact_get_status is not None:
                status = self.artifact_get_status
            self._send(
                status,
                b"",
                self.artifact_content_type,
                extra,
            )
            return
        self._send(404, b"missing\n", "text/plain; charset=utf-8")

    do_HEAD = do_GET

    def log_message(self, *_args: Any) -> None:
        pass


class SiteAlertTests(unittest.TestCase):
    def setUp(self) -> None:
        _Handler.version_digest = DIGEST
        _Handler.page_status = 200
        _Handler.page_digest = DIGEST
        _Handler.page_link_digest = DIGEST
        _Handler.page_body_override = None
        _Handler.page_reason = ""
        _Handler.stable_status = 307
        _Handler.stable_head_status = None
        _Handler.stable_path = ""
        _Handler.stable_reason = ""
        _Handler.stable_body = b""
        _Handler.manifest_status = 200
        _Handler.manifest_digest = DIGEST
        _Handler.artifact_status = 200
        _Handler.artifact_get_status = None
        _Handler.artifact_size_header = "3"
        _Handler.artifact_head_omits_size = False
        _Handler.artifact_content_type = "application/zip"
        _Handler.stable_omit_location = False
        _Handler.version_size = 3
        _Handler.requests = []
        self.server = OffGridHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_a_healthy_page_and_redirect_record_zero_alerts(self) -> None:
        result = check_site_health(self.base)
        self.assertTrue(result["ok"])
        self.assertEqual(result["metrics"]["failures"], 0)
        self.assertEqual(result["metrics"]["page_503"], 0)
        self.assertEqual(result["metrics"]["stable_503"], 0)
        self.assertEqual(result["metrics"]["stable_head_503"], 0)
        self.assertTrue(result["metrics"]["validator_match"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 0)
        self.assertEqual(result["page"]["links"], [DIGEST])

    def test_page_503_is_an_alert_with_the_worker_reason(self) -> None:
        _Handler.page_status = 503
        _Handler.page_reason = "validator_mismatch"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["page_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "page_503")
        self.assertIn("validator_mismatch", result["alerts"][0]["detail"])

    def test_stable_503_is_an_alert(self) -> None:
        _Handler.stable_status = 503
        _Handler.stable_reason = "provenance_mismatch"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["stable_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "stable_503")

    def test_stable_head_503_is_an_alert(self) -> None:
        _Handler.stable_head_status = 503
        _Handler.stable_reason = "validator_mismatch"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["stable_503"], 0)
        self.assertEqual(result["metrics"]["stable_head_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "stable_head_503")

    def test_page_digest_mismatch_is_an_alert(self) -> None:
        _Handler.page_digest = "b" * 64
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "validator_mismatch")

    def test_page_link_mismatch_is_an_alert(self) -> None:
        _Handler.page_link_digest = "e" * 64
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["page_links_match"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_page_needs_all_three_marked_downloads(self) -> None:
        _Handler.page_body_override = (
            f'<code data-release-digest>{DIGEST}</code>'
            f'<a href="/offgrid-portable-{DIGEST}.zip" '
            "data-release-download>only</a>"
        ).encode()
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["page_links_match"])
        self.assertIn("expected at least 3", result["alerts"][0]["detail"])

    def test_unmarked_download_link_is_an_alert(self) -> None:
        _Handler.page_body_override = (
            f'<code data-release-digest>{DIGEST}</code>'
            + "".join(
                f'<a href="/offgrid-portable-{DIGEST}.zip" '
                "data-release-download>download</a>"
                for _ in range(3)
            )
            + '<a href="/offgrid-portable.zip">old</a>'
        ).encode()
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertIn("unmarked download", result["alerts"][0]["detail"])

    def test_stable_redirect_with_a_query_is_an_alert(self) -> None:
        _Handler.stable_path = f"/offgrid-portable-{DIGEST}.zip?download=1"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["validator_match"])
        self.assertIn("stable target", result["alerts"][0]["detail"])

    def test_stable_redirect_with_a_fragment_is_an_alert(self) -> None:
        _Handler.stable_path = f"/offgrid-portable-{DIGEST}.zip#download"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["validator_match"])
        self.assertIn("stable target", result["alerts"][0]["detail"])

    def test_stable_redirect_to_another_host_is_an_alert(self) -> None:
        _Handler.stable_path = (
            f"https://example.invalid/offgrid-portable-{DIGEST}.zip"
        )
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["validator_match"])
        self.assertFalse(result["stable"]["same_origin"])

    def test_a_307_without_a_location_is_an_alert(self) -> None:
        _Handler.stable_omit_location = True
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["validator_match"])
        self.assertIn("Location", result["alerts"][0]["detail"])

    def test_missing_artifact_size_in_version_is_an_alert(self) -> None:
        _Handler.version_size = None
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["artifact_size_match"])
        self.assertFalse(result["metrics"]["validator_match"])
        self.assertEqual(result["alerts"][0]["kind"], "validator_mismatch")

    def test_missing_head_size_marks_validator_partial(self) -> None:
        _Handler.artifact_size_header = ""
        result = check_site_health(self.base)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["metrics"]["artifact_size_match"])
        self.assertIsNone(result["metrics"]["validator_match"])

    def test_large_page_503_still_records_metrics(self) -> None:
        _Handler.page_status = 503
        _Handler.page_body_override = b"x" * (600 * 1024)
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["page_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "page_503")

    def test_stable_target_mismatch_is_an_alert(self) -> None:
        _Handler.stable_path = f"/offgrid-portable-{'c' * 64}.zip"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_head_without_size_falls_back_to_get_headers(self) -> None:
        _Handler.artifact_head_omits_size = True
        result = check_site_health(self.base)
        self.assertTrue(result["ok"])
        self.assertTrue(result["metrics"]["artifact_size_match"])
        self.assertTrue(result["metrics"]["validator_match"])
        artifact_path = f"/offgrid-portable-{DIGEST}.zip"
        self.assertEqual(_Handler.requests.count(artifact_path), 2)

    def test_head_without_size_and_failed_get_fallback_alerts(self) -> None:
        _Handler.artifact_head_omits_size = True
        _Handler.artifact_get_status = 503
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["artifact_status"], 503)
        self.assertEqual(result["metrics"]["artifact_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "artifact_503")

    def test_artifact_size_mismatch_is_an_alert(self) -> None:
        _Handler.artifact_size_header = "4"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["artifact_size_match"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_zero_artifact_size_is_a_mismatch(self) -> None:
        _Handler.artifact_size_header = "0"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["artifact_size_match"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_artifact_content_type_mismatch_is_an_alert(self) -> None:
        _Handler.artifact_content_type = "text/plain"
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"]["artifact_content_type_match"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_manifest_digest_mismatch_is_an_alert(self) -> None:
        _Handler.manifest_digest = "d" * 64
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["validator_mismatch"], 1)

    def test_large_stable_503_still_records_metrics(self) -> None:
        _Handler.stable_status = 503
        _Handler.stable_body = b"x" * 4096
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["stable_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "stable_503")

    def test_artifact_head_503_is_an_alert(self) -> None:
        _Handler.artifact_status = 503
        result = check_site_health(self.base)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["artifact_503"], 1)
        self.assertEqual(result["alerts"][0]["kind"], "artifact_503")

    def test_require_validator_rejects_a_partial_check(self) -> None:
        _Handler.artifact_size_header = ""
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = alert_main(
                ["--url", self.base, "--require-validator", "--json"]
            )
        self.assertEqual(status, 1)
        self.assertIn("validator_incomplete", stderr.getvalue())

    def test_healthy_cli_exits_zero(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            status = alert_main(["--url", self.base, "--json"])
        self.assertEqual(status, 0)
        self.assertTrue(json.loads(stdout.getvalue())["ok"])

    def test_cli_writes_metrics_and_returns_one_on_alert(self) -> None:
        _Handler.page_status = 503
        _Handler.page_reason = "manifest_unavailable"
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "site-health.json"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(
                stderr
            ):
                status = alert_main(
                    ["--url", self.base, "--json", "--output", str(output)]
                )
            self.assertEqual(status, 1)
            self.assertIn("ALERT page_503", stderr.getvalue())
            saved = json.loads(output.read_text(encoding="utf-8"))
        self.assertFalse(saved["ok"])
        self.assertEqual(saved["metrics"]["page_503"], 1)


class PostDeployWorkflowTests(unittest.TestCase):
    def test_workflow_runs_the_probe_and_keeps_evidence(self) -> None:
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "site-health.yml"
        ).read_text(encoding="utf-8")
        for trigger in ("workflow_dispatch:", "repository_dispatch:", "deployment_status:"):
            self.assertIn(trigger, workflow)
        for expected in (
            "Post-deploy site health",
            "scripts/alert_site_health.py",
            "--require-validator",
            "--output site-health.json",
            "https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page",
            "actions/upload-artifact@",
            "if: always()",
            "if-no-files-found: error",
        ):
            self.assertIn(expected, workflow)
        self.assertIn("github.event.deployment_status.state == 'success'", workflow)


if __name__ == "__main__":
    unittest.main()
