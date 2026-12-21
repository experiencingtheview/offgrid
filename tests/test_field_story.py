"""Tests for the local oral-history keeper (offgrid.field_story)."""

from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import field_story
from offgrid.field_story import StoryError, StoryKeeper

REPO_ROOT = Path(__file__).resolve().parents[1]


def _cli(argv):
    parser = argparse.ArgumentParser(prog="offgrid story")
    field_story.add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_story.handle_cli(args)
    return code, out.getvalue()


class StoryKeeperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "rig"
        self.keeper = StoryKeeper(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _story(self, **kwargs):
        params = dict(
            title="Crossing the river",
            speaker="Grandma",
            text="We crossed the river in 1962 with two horses and a cart.",
            date="1962",
            tags=["river", "family"],
        )
        params.update(kwargs)
        return self.keeper.add_story(**params)

    def test_add_list_show_and_validation(self) -> None:
        story = self._story()
        self.assertEqual(len(story["id"]), 12)
        self.assertEqual(story["speaker"], "Grandma")
        stories = self.keeper.list_stories()
        self.assertEqual(len(stories), 1)
        shown = self.keeper.show(story["id"])
        self.assertEqual(shown["title"], "Crossing the river")
        self.assertEqual(self.keeper.show("crossing the river")["id"], story["id"])
        with self.assertRaises(StoryError):
            self.keeper.add_story("", "Grandma", "text")
        with self.assertRaises(StoryError):
            self.keeper.add_story("Title", "Grandma", "   ")
        with self.assertRaises(StoryError):
            self.keeper.show("missing-id")
        self.assertIn("unencrypted", field_story.PRIVACY_NOTE)
        self.assertEqual(field_story.StoryKeeper(self.root).status()["count"], 1)

    def test_search_is_case_insensitive_across_fields(self) -> None:
        first = self._story()
        second = self.keeper.add_story(
            "Barn raising",
            "Uncle Joe",
            "The whole valley came to help raise the barn.",
            tags=["barn"],
        )
        self.assertEqual([s["id"] for s in self.keeper.search("GRANDMA")], [first["id"]])
        self.assertEqual([s["id"] for s in self.keeper.search("two horses")], [first["id"]])
        self.assertEqual([s["id"] for s in self.keeper.search("uncle joe")], [second["id"]])
        self.assertEqual([s["id"] for s in self.keeper.search("valley")], [second["id"]])
        self.assertEqual([s["id"] for s in self.keeper.search("RIVER")], [first["id"]])
        self.assertEqual(self.keeper.search("nothing matches"), [])
        with self.assertRaises(StoryError):
            self.keeper.search("   ")

    def test_transcribe_uses_fake_local_transcriber(self) -> None:
        calls = []

        def fake(seconds=8.0):
            calls.append(seconds)
            return True, "The old mill stood by the creek.", "ok"

        keeper = StoryKeeper(self.root, transcriber=fake)
        result = keeper.transcribe(seconds=5)
        self.assertTrue(result["ok"])
        self.assertTrue(result["local_only"])
        self.assertEqual(result["text"], "The old mill stood by the creek.")
        self.assertEqual(calls, [5.0])
        self.assertIn("errors", result["note"])

        keeper2 = StoryKeeper(self.root, transcriber=lambda: "A plain string transcript.")
        self.assertEqual(keeper2.transcribe()["text"], "A plain string transcript.")

        def failing(seconds=8.0):
            raise OSError("no microphone")

        keeper3 = StoryKeeper(self.root, transcriber=failing)
        bad = keeper3.transcribe()
        self.assertFalse(bad["ok"])
        self.assertIn("No audio left this machine", bad["message"])
        with self.assertRaises(StoryError):
            keeper3.transcribe(seconds="soon")

    def test_no_local_engine_is_honest_and_never_uploads(self) -> None:
        with mock.patch(
            "offgrid.voice.listen",
            return_value=(False, "", "no offline microphone recognizer found"),
        ):
            result = StoryKeeper(self.root).transcribe()
        self.assertFalse(result["ok"])
        self.assertEqual(result["text"], "")
        self.assertIn("No audio left this machine", result["message"])

    def test_backup_verify_and_backup_record(self) -> None:
        story = self._story()
        dest = self.root / "backups" / "stories-backup.json"
        result = self.keeper.backup(dest)
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 1)
        self.assertTrue(dest.is_file())
        payload = json.loads(dest.read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], "offgrid-stories-backup/1")
        self.assertEqual(payload["stories"][0]["id"], story["id"])
        self.assertEqual(len(payload["sha256"]), 64)
        verified = StoryKeeper(self.root).verify_backup(dest)
        self.assertTrue(verified["ok"])
        self.assertEqual(verified["count"], 1)
        records = StoryKeeper(self.root).backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["sha256"], payload["sha256"])
        self.assertEqual(StoryKeeper(self.root).status()["backup_count"], 1)

    def test_tampered_backup_fails_verify_plainly(self) -> None:
        self._story()
        dest = self.root / "backup.json"
        self.keeper.backup(dest)
        payload = json.loads(dest.read_text(encoding="utf-8"))
        payload["stories"][0]["text"] = "This was changed after the backup."
        dest.write_text(json.dumps(payload), encoding="utf-8")
        report = StoryKeeper(self.root).verify_backup(dest)
        self.assertFalse(report["ok"])
        self.assertIn("checksum", report["message"].lower())
        with self.assertRaises(StoryError):
            StoryKeeper(self.root).restore_backup(dest)

    def test_backup_refuses_symlink_and_leaves_target_alone(self) -> None:
        self._story()
        target = self.root / "real-target.json"
        target.write_text("keep me", encoding="utf-8")
        link = self.root / "link.json"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(StoryError):
            self.keeper.backup(link)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me")
        self.assertFalse(Path(str(link) + ".tmp").exists())

    def test_restore_merges_new_stories_only(self) -> None:
        first = self._story()
        second = self._story(
            title="Second story",
            speaker="Grandpa",
            text="A second story that the other rig does not have.",
        )
        dest = self.root / "backup.json"
        self.keeper.backup(dest)
        other_root = Path(self.temp.name) / "other"
        other = StoryKeeper(other_root)
        local = other.add_story("Local story", "Me", "This one stays here.")
        # Seed a second workspace where the same id has a local edit.
        state_path = other_root / ".offgrid" / "field" / "stories.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["stories"].append(
            {
                "id": first["id"],
                "title": "My edited title",
                "speaker": "Me",
                "text": "Local edit must win.",
                "date": "",
                "tags": [],
                "audio_ref": "",
                "added_at": "2026-01-01T00:00:00Z",
            }
        )
        state_path.write_text(json.dumps(state), encoding="utf-8")
        other = StoryKeeper(other_root)
        result = other.restore_backup(dest)
        self.assertTrue(result["ok"])
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["total"], 3)
        titles = {s["id"]: s["title"] for s in other.list_stories()}
        self.assertEqual(titles[first["id"]], "My edited title")
        self.assertEqual(titles[second["id"]], "Second story")
        self.assertEqual(titles[local["id"]], "Local story")
        # Restoring the same backup again adds nothing and deletes nothing.
        again = other.restore_backup(dest)
        self.assertEqual(again["added"], 0)
        self.assertEqual(again["total"], 3)

    def test_backup_from_other_source_is_not_accepted(self) -> None:
        bad = Path(self.temp.name) / "bad.json"
        bad.write_text('{"format": "something-else", "stories": []}', encoding="utf-8")
        report = self.keeper.verify_backup(bad)
        self.assertFalse(report["ok"])
        self.assertIn("not a story keeper backup", report["message"].lower())

    def test_cli_flow_json(self) -> None:
        code, out = _cli(
            [
                "add",
                "--title",
                "The old mill",
                "--speaker",
                "Grandpa",
                "--text",
                "The mill stood by the creek until the flood.",
                "--tag",
                "mill",
                "--audio-ref",
                "tapes/mill.wav",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        story = json.loads(out)
        ident = story["id"]
        code, out = _cli(["list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out = _cli(["search", "flood", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["stories"][0]["id"], ident)
        code, out = _cli(["show", ident, "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["speaker"], "Grandpa")
        backup_path = Path(self.temp.name) / "owner-backup.json"
        code, out = _cli(
            ["backup", "--out", str(backup_path), "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(backup_path.is_file())
        code, out = _cli(["verify", "--file", str(backup_path), "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["ok"])
        other = Path(self.temp.name) / "cli-other"
        code, out = _cli(
            ["restore", "--file", str(backup_path), "--workspace", str(other), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["added"], 1)
        code, out = _cli(["status", "--workspace", str(other), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)

    def test_cli_transcribe_failure_is_plain(self) -> None:
        with mock.patch.object(
            StoryKeeper,
            "transcribe",
            return_value={
                "ok": False,
                "text": "",
                "message": "no engine. No audio left this machine.",
            },
        ):
            code, out = _cli(["transcribe", "--workspace", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("No audio left this machine", out)

    def test_source_has_no_network_imports(self) -> None:
        source = (REPO_ROOT / "offgrid" / "field_story.py").read_text(encoding="utf-8")
        for pattern in ("import urllib", "import requests", "import socket", "http.client", "httpx", "aiohttp"):
            with self.subTest(pattern=pattern):
                self.assertNotIn(pattern, source)


if __name__ == "__main__":
    unittest.main()
