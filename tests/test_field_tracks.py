"""Tests for the local Animal Track & Sign ID guide (offgrid.field_tracks)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_sources, field_tracks
from offgrid.field_tracks import (
    CATALOG,
    LIMITS,
    REQUIRED_FIELDS,
    TrackError,
    TrackGuide,
)


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid tracks")
    field_tracks.add_arguments(parser)
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_tracks.handle_cli(parser.parse_args(list(argv)))
    return code, out.getvalue(), err.getvalue()


class TrackGuideTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "ws"
        self.root.mkdir()
        self.source = Path(self.temp.name) / "photo.jpg"
        self.source.write_bytes(b"\xff\xd8track-photo-bytes")
        self.guide = TrackGuide(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_catalog_has_at_least_twelve_animals_with_required_fields(self) -> None:
        rows = self.guide.catalog()
        self.assertGreaterEqual(len(rows), 12)
        self.assertEqual(len(rows), len(CATALOG))
        ids = [row["id"] for row in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for row in rows:
            for key in REQUIRED_FIELDS:
                self.assertIn(key, row)
                self.assertTrue(row[key] not in (None, "", []), f"{row['id']} missing {key}")
            self.assertIn(row["claws"], ("yes", "no", "sometimes", "unknown"))
            self.assertEqual(len(row["front_size_in"]), 2)
            self.assertEqual(len(row["hind_size_in"]), 2)
            self.assertLessEqual(row["front_size_in"][0], row["front_size_in"][1])
            self.assertLessEqual(row["hind_size_in"][0], row["hind_size_in"][1])

    def test_show_known_and_unknown_animal(self) -> None:
        deer = self.guide.show("deer")
        self.assertIn("Deer", deer["name"])
        with self.assertRaises(TrackError):
            self.guide.show("dragon")

    def test_identify_cloven_hoof_matches_deer_first(self) -> None:
        result = self.guide.identify(toes=2, claws="no", gait="walk", habitat="woods")
        self.assertEqual(result["certainty"], "possible matches only")
        self.assertTrue(result["matches"])
        self.assertEqual(result["matches"][0]["id"], "deer")
        self.assertIn("possible", result["matches"][0]["caveats"][0].lower())
        self.assertIn("safety", result)
        self.assertIn("possible match", result["note"].lower())

    def test_identify_raccoon_hand_like_sign(self) -> None:
        result = self.guide.identify(toes=5, claws="yes", sign="hand-like prints", habitat="creeks")
        self.assertTrue(result["matches"])
        self.assertEqual(result["matches"][0]["id"], "raccoon")
        self.assertTrue(any("hand-like" in row["safety_note"].lower() or "rabies" in row["safety_note"].lower() for row in result["matches"][:1]))

    def test_identify_four_toed_canines_and_size_filter(self) -> None:
        result = self.guide.identify(toes=4, claws="yes", size_in=2.8, gait="trot")
        ids = [row["id"] for row in result["matches"]]
        self.assertIn("coyote", ids)
        self.assertIn("domestic-dog", ids)
        self.assertNotIn("deer", ids)
        self.assertNotIn("domestic-cat", ids)
        cat = self.guide.identify(toes=4, claws="no", size_in=1.4, gait="walk")
        self.assertEqual(cat["matches"][0]["id"], "domestic-cat")

    def test_identify_no_filters_refused(self) -> None:
        with self.assertRaises(TrackError):
            self.guide.identify()
        with self.assertRaises(TrackError):
            self.guide.identify(toes=99)
        with self.assertRaises(TrackError):
            self.guide.identify(claws="maybe")

    def test_identify_impossible_size_returns_honest_empty_result(self) -> None:
        result = self.guide.identify(size_in=29, toes=2)
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["certainty"], "possible matches only")
        self.assertIn("no local animal matched", result["note"].lower())
        self.assertTrue(result["safety"]["sources"])

    def test_photo_add_copies_hashes_and_keeps_original(self) -> None:
        original = self.source.read_bytes()
        observation = self.guide.photo_add("Front gate print", str(self.source), note="wet soil")
        self.assertFalse(observation["analyzed_by_offgrid"])
        self.assertEqual(observation["photo"]["sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(observation["photo"]["bytes"], len(original))
        self.assertEqual(self.source.read_bytes(), original)
        copy = self.root / observation["photo"]["path"]
        self.assertTrue(copy.is_file())
        self.assertEqual(copy.read_bytes(), original)
        rows = self.guide.list_observations()
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.guide.show_observation(observation["id"])["label"], "Front gate print")
        with self.assertRaises(TrackError):
            self.guide.show_observation("missing")

    def test_photo_add_rejects_link_empty_and_missing(self) -> None:
        link = Path(self.temp.name) / "link.jpg"
        try:
            link.symlink_to(self.source)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(TrackError):
                self.guide.photo_add("linked", str(link))
        with self.assertRaises(TrackError):
            self.guide.photo_add("missing", str(Path(self.temp.name) / "nope.jpg"))
        empty = Path(self.temp.name) / "empty.jpg"
        empty.write_bytes(b"")
        with self.assertRaises(TrackError):
            self.guide.photo_add("empty", str(empty))
        with self.assertRaises(TrackError):
            self.guide.photo_add("", str(self.source))

    def test_safety_block_complete_and_official_sources(self) -> None:
        safety = self.guide.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertIn("rabies", safety["why"].lower())
        self.assertIn("soap and water", safety["stop_and_get_help"].lower())
        source_ids = {row["id"] for row in safety["sources"]}
        self.assertIn("cdc-rabies", source_ids)
        for source in safety["sources"]:
            host = source["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                host,
            )
            self.assertTrue(source["supports"].strip())

    def test_limits_state_and_no_image_analysis_claim(self) -> None:
        self.assertIn("possible matches only", LIMITS.lower())
        self.assertIn("never follow", LIMITS.lower())
        self.assertIn("does not analyze", LIMITS.lower())
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_tracks.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("does not analyze images", text)
        self.assertIn("possible matches only", text)

    def test_persistence_across_instances(self) -> None:
        self.guide.photo_add("Mud track", str(self.source))
        fresh = TrackGuide(self.root)
        self.assertEqual(len(fresh.list_observations()), 1)
        self.assertEqual(fresh.list_observations()[0]["label"], "Mud track")


class TrackCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "ws"
        self.root.mkdir()
        self.source = Path(self.temp.name) / "track.png"
        self.source.write_bytes(b"\x89PNGtrack")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root)])

    def test_catalog_and_show_cli(self) -> None:
        code, out, _ = self._ws("catalog", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertGreaterEqual(data["count"], 12)
        self.assertIn("limits", data)
        code, out, _ = self._ws("show", "raccoon", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["id"], "raccoon")
        code, out, _ = self._ws("show", "missing", "--json")
        self.assertEqual(code, 2, out)
        self.assertIn("error", json.loads(out))

    def test_identify_cli_json_and_plain(self) -> None:
        code, out, _ = self._ws(
            "identify", "--toes", "2", "--claws", "no", "--gait", "walk", "--json"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["matches"][0]["id"], "deer")
        self.assertEqual(data["certainty"], "possible matches only")
        self.assertIn("why", out)
        code, out, _ = self._ws("identify", "hand-like prints", "--toes", "5", "--claws", "yes")
        self.assertEqual(code, 0, out)
        self.assertIn("possible matches only", out.lower())
        self.assertIn("Raccoon", out)
        code, out, _ = self._ws("identify", "--json")
        self.assertEqual(code, 2, out)
        self.assertIn("error", json.loads(out))

    def test_photo_add_and_observations_cli(self) -> None:
        code, out, _ = self._ws(
            "photo-add", "--label", "Creek mud", "--photo", str(self.source), "--note", "after rain", "--json"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["id"])
        self.assertFalse(data["analyzed_by_offgrid"])
        code, out, _ = self._ws("observations", "--json")
        self.assertEqual(code, 0, out)
        self.assertIn("Creek mud", out)
        code, out, _ = self._ws("photo-add", "--label", "No photo")
        self.assertEqual(code, 2, out)

    def test_safety_and_sources_cli(self) -> None:
        code, out, _ = self._ws("safety", "--json")
        self.assertEqual(code, 0, out)
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertIn(key, json.loads(out))
        code, out, _ = self._ws("sources", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["sources"])
        self.assertIn("limits", data)


class TrackPolicyTests(unittest.TestCase):
    def test_no_network_imports(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_tracks.py").read_text(
            encoding="utf-8"
        )
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)

    def test_all_cited_sources_are_official(self) -> None:
        for source_id in (
            "cdc-rabies",
            "ready-animals",
            "ready-plan",
            "medlineplus-first-aid",
        ):
            with self.subTest(source=source_id):
                record = field_sources.SOURCES[source_id]
                self.assertTrue(record["url"].startswith("https://"))
                self.assertTrue(record["publisher"].strip())
                self.assertTrue(record["supports"].strip())


if __name__ == "__main__":
    unittest.main()
