"""Offline map packs verify integrity, show coverage/storage, and keep no tracking."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from offgrid import _ed25519, map_packs, release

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
            with self.assertRaises(map_packs.MapPackError):
                map_packs.fetch_map_pack(temp, "")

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
