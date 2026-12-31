"""Offline map packs verify integrity, show coverage/storage, and keep no tracking."""

import tempfile
import threading
import unittest
import urllib.error
import zipfile
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest.mock import patch

from offgrid import _ed25519, map_packs, release
from offgrid.http_servers import OffGridHTTPServer

SEED = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
PUBLIC = _ed25519.public_key(SEED)
KEY_ID = release.key_id_for_public_key(PUBLIC)
KEYS = {KEY_ID: PUBLIC.hex()}


def _build(path: Path, **kwargs):
    tile = path.parent / f"tile-{path.name}.geojson"
    tile.write_text("{\"type\":\"FeatureCollection\",\"features\":[]}", encoding="utf-8")
    return map_packs.build_map_pack(
        "mount-rainier",
        "Mount Rainier area",
        [46.7, -122.0, 47.0, -121.5],
        {"min": 8, "max": 14},
        {"tiles/8/1/2.geojson": tile},
        path,
        source_note="test map",
        **kwargs,
    )


class MapPackTests(unittest.TestCase):
    def test_build_verify_and_signature_trust(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            signed = root / "region.ogmap"
            _build(signed, signing_seed=SEED)
            report = map_packs.verify_map_pack(signed, trusted_keys=KEYS, require_signature=True)
            self.assertTrue(report["ok"])
            self.assertEqual(report["signature_status"], "trusted")
            self.assertEqual(report["signature_key_id"], KEY_ID)
            self.assertEqual(report["bounds"], [46.7, -122.0, 47.0, -121.5])
            untrusted = map_packs.verify_map_pack(signed)
            self.assertEqual(untrusted["signature_status"], "untrusted")
            with self.assertRaises(map_packs.MapPackError):
                map_packs.verify_map_pack(signed, require_signature=True)
            wrong = map_packs.verify_map_pack(signed, trusted_keys={}, require_signature=False)
            self.assertEqual(wrong["signature_status"], "untrusted")

    def test_unsigned_pack_verifies_integrity_but_fails_required_signature(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plain.ogmap"
            _build(path)
            report = map_packs.verify_map_pack(path)
            self.assertEqual(report["signature_status"], "unsigned")
            self.assertTrue(report["ok"])
            with self.assertRaises(map_packs.MapPackError):
                map_packs.verify_map_pack(path, require_signature=True)

    def test_tampered_file_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            good = root / "good.ogmap"
            _build(good)
            bad = root / "bad.ogmap"
            with zipfile.ZipFile(good) as old, zipfile.ZipFile(bad, "w") as new:
                for info in old.infolist():
                    data = old.read(info)
                    if info.filename.endswith(".geojson"):
                        data += b" tampered"
                    new.writestr(info.filename, data)
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs.verify_map_pack(bad)
            self.assertIn("mismatch", str(caught.exception).lower())

    def test_fetch_local_pack_lists_coverage_storage_and_stays_offline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.ogmap"
            _build(source, signing_seed=SEED)
            workspace = root / "ws"
            workspace.mkdir()
            saved = map_packs.fetch_map_pack(
                workspace, source, trusted_keys=KEYS, require_signature=True
            )
            self.assertFalse(saved["reused_existing"])
            self.assertTrue(Path(saved["saved"]).is_file())
            again = map_packs.fetch_map_pack(workspace, source, trusted_keys=KEYS, require_signature=True)
            self.assertTrue(again["reused_existing"])
            listing = map_packs.list_map_packs(workspace)
            self.assertEqual(listing["pack_count"], 1)
            self.assertEqual(listing["verified_count"], 1)
            self.assertFalse(listing["network_used"])
            self.assertIn("no download history", listing["tracking"])
            self.assertEqual(listing["coverage"][0]["region_id"], "mount-rainier")
            self.assertGreater(listing["storage_bytes"], 0)
            text = "\n".join(map_packs.format_list(listing))
            self.assertIn("coverage", text)
            self.assertIn("Tracking: none", text)
            self.assertIn("offline", text.lower())

    def test_plain_http_fetch_and_missing_source_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs.fetch_map_pack(temp, "http://example.com/a.ogmap")
            self.assertIn("https", str(caught.exception))
            called = []
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs.fetch_map_pack(temp, "https://", fetcher=lambda *args: called.append(args))
            self.assertIn("URL", str(caught.exception))
            self.assertEqual(called, [])
            with self.assertRaises(map_packs.MapPackError):
                map_packs.fetch_map_pack(temp, "")

    def test_fetch_refuses_non_https_redirects(self):
        locations = {
            "/to-http": "http://127.0.0.1:1/evil.ogmap",
            "/to-file": "file:///etc/hosts",
            "/to-ftp": "ftp://example.test/evil.ogmap",
        }

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(302)
                self.send_header("Location", locations.get(self.path, "http://127.0.0.1:1/evil.ogmap"))
                self.end_headers()

            def log_message(self, *args):
                return

        server = OffGridHTTPServer(("127.0.0.1", 0), RedirectHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            for path in locations:
                with self.subTest(location=locations[path]):
                    with self.assertRaises(urllib.error.URLError) as caught:
                        map_packs._https_opener().open(base + path, timeout=5)
                    error = caught.exception
                    text = str(error)
                    if hasattr(error, "close"):
                        error.close()
                    self.assertRegex(text, r"non-https|not allowed")
            with tempfile.TemporaryDirectory() as temp:
                target = Path(temp) / "download.ogmap"
                with self.assertRaises(map_packs.MapPackError) as caught:
                    map_packs._download_to_file(base + "/to-http", target, timeout=5)
                self.assertIn("https", str(caught.exception))
                self.assertFalse(target.exists())
                called = []
                with self.assertRaises(map_packs.MapPackError) as caught:
                    map_packs.fetch_map_pack(temp, base + "/to-http", fetcher=lambda *args: called.append(args))
                self.assertIn("https", str(caught.exception))
                self.assertEqual(called, [])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self._assert_fetch_redirect_refusal_is_wrapped()

    def _assert_fetch_redirect_refusal_is_wrapped(self):
        class RefusingOpener:
            def open(self, request, timeout=None):
                raise urllib.error.URLError("request redirect to a non-https address was refused")

        with tempfile.TemporaryDirectory() as temp:
            with patch.object(map_packs, "_https_opener", return_value=RefusingOpener()):
                with self.assertRaises(map_packs.MapPackError) as caught:
                    map_packs.fetch_map_pack(temp, "https://example.test/start.ogmap")
            self.assertIn("non-https", str(caught.exception))

    def test_https_opener_is_used_for_download_and_bad_url_is_plain(self):
        calls = []

        class FakeResponse:
            def __init__(self, data):
                self.data = data
                self.sent = False

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, size):
                if self.sent:
                    return b""
                self.sent = True
                return self.data

        class FakeOpener:
            def open(self, request, timeout=None):
                calls.append((request.full_url, timeout))
                return FakeResponse(b"opaque-map-pack")

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "download.ogmap"
            map_packs._download_to_file(
                "https://example.test/region.ogmap", target, timeout=4.5, opener=FakeOpener()
            )
            self.assertEqual(calls, [("https://example.test/region.ogmap", 4.5)])
            self.assertEqual(target.read_bytes(), b"opaque-map-pack")
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs._download_to_file("https://[bad", Path(temp) / "bad.ogmap")
            self.assertIn("URL", str(caught.exception))

    def test_fetch_expected_sha_and_existing_different_pack_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.ogmap"
            _build(source)
            workspace = root / "ws"
            workspace.mkdir()
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs.fetch_map_pack(workspace, source, expected_sha256="0" * 64)
            self.assertIn("SHA-256", str(caught.exception))
            map_packs.fetch_map_pack(workspace, source)
            other = root / "other.ogmap"
            other.write_bytes(source.read_bytes())
            map_packs.fetch_map_pack(workspace, other)
            # A different pack for the same region is refused instead of overwriting.
            different = root / "different.ogmap"
            other_tile = root / "tile3.geojson"
            other_tile.write_text("{}", encoding="utf-8")
            map_packs.build_map_pack(
                "mount-rainier", "Mount Rainier area", [46.7, -122.0, 47.0, -121.5],
                {"min": 8, "max": 14}, {"tiles/8/1/3.geojson": other_tile}, different,
            )
            with self.assertRaises(map_packs.MapPackError) as caught:
                map_packs.fetch_map_pack(workspace, different)
            self.assertIn("already saved", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
