"""Tests for the local Sound Library of Place (offgrid.field_sound)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import field_sound
from offgrid.field_sound import SoundError, SoundLibrary


def _args(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    sound = sub.add_parser("sound")
    field_sound.add_arguments(sound)
    return parser.parse_args(["sound"] + list(argv))


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_sound.handle_cli(_args(argv))
    return code, out.getvalue(), err.getvalue()


class SoundLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source_dir = Path(tempfile.mkdtemp())
        self.wav_bytes = b"RIFF" + b"\x00" * 120 + b"WAVEdata"

    def tearDown(self) -> None:
        self.temp.cleanup()
        for child in sorted(self.source_dir.rglob("*"), reverse=True):
            try:
                if child.is_file() or child.is_symlink():
                    child.unlink()
                elif child.is_dir():
                    child.rmdir()
            except OSError:
                pass
        try:
            self.source_dir.rmdir()
        except OSError:
            pass

    def _wav(self, name="clip.wav", data=None):
        path = self.source_dir / name
        path.write_bytes(self.wav_bytes if data is None else data)
        return path

    def test_consent_enable_disable_and_record_refusal(self) -> None:
        library = SoundLibrary(self.root)
        with self.assertRaises(SoundError):
            library.enable(consent=False)
        self.assertFalse(library.status()["recording_enabled"])
        with self.assertRaises(SoundError):
            library.record("Rain", recorder=lambda seconds: (True, self.wav_bytes, "ok"))
        status = library.enable(consent=True)
        self.assertTrue(status["recording_enabled"])
        self.assertTrue(status["consent"])
        # Record works while enabled.
        saved = library.record("Rain", recorder=lambda seconds: (True, self.wav_bytes, "ok"))
        self.assertTrue(saved["ok"])
        self.assertEqual(len(library.list_clips()), 1)
        library.disable()
        self.assertFalse(library.status()["recording_enabled"])
        self.assertFalse(library.status()["consent"])
        with self.assertRaises(SoundError):
            library.record("Rain again", recorder=lambda seconds: (True, self.wav_bytes, "ok"))
        # Saved clips stay after consent is revoked.
        self.assertEqual(len(library.list_clips()), 1)

    def test_fake_recorder_bytes_saves_hash_and_audio(self) -> None:
        library = SoundLibrary(self.root)
        library.enable(consent=True)
        result = library.record(
            "Creek at dawn",
            place="East wash",
            seconds=12.5,
            tags=["water", "morning", "water"],
            note="Small flow after rain.",
            recorder=lambda seconds: (True, self.wav_bytes, "recorded"),
        )
        self.assertTrue(result["ok"])
        clip = result["clip"]
        self.assertEqual(clip["title"], "Creek at dawn")
        self.assertEqual(clip["place"], "East wash")
        self.assertEqual(clip["seconds"], 12.5)
        self.assertEqual(clip["tags"], ["water", "morning"])
        self.assertEqual(clip["sha256"], hashlib.sha256(self.wav_bytes).hexdigest())
        self.assertEqual(clip["bytes"], len(self.wav_bytes))
        audio_path = self.root / clip["audio_file"]
        self.assertTrue(audio_path.is_file())
        self.assertEqual(audio_path.read_bytes(), self.wav_bytes)
        self.assertTrue(clip["audio_file"].startswith(".offgrid/field/sounds/audio/"))

    def test_fake_recorder_path_is_copied_and_original_kept(self) -> None:
        library = SoundLibrary(self.root)
        library.enable(consent=True)
        original = self._wav("original.wav")
        before = hashlib.sha256(original.read_bytes()).hexdigest()
        result = library.record(
            "Mill wheel", recorder=lambda seconds: (True, str(original), "recorded")
        )
        self.assertTrue(result["ok"])
        copied = self.root / result["clip"]["audio_file"]
        self.assertEqual(copied.read_bytes(), self.wav_bytes)
        self.assertTrue(original.is_file())
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), before)
        self.assertNotEqual(copied, original)

    def test_missing_or_empty_audio_fails_and_stores_nothing(self) -> None:
        library = SoundLibrary(self.root)
        library.enable(consent=True)
        failed = library.record("Bad", recorder=lambda seconds: (False, b"", "no microphone"))
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["message"], "no microphone")
        empty = library.record("Empty", recorder=lambda seconds: (True, b"", "empty"))
        self.assertFalse(empty["ok"])
        missing = library.record(
            "Missing", recorder=lambda seconds: (True, str(self.source_dir / "nope.wav"), "x")
        )
        self.assertFalse(missing["ok"])
        self.assertEqual(library.list_clips(), [])
        self.assertEqual(list((self.root / ".offgrid").rglob("*.wav")), [])

    def test_import_audio_copies_and_hashes_without_touching_original(self) -> None:
        library = SoundLibrary(self.root)
        original = self._wav("market.wav")
        before = original.read_bytes()
        result = library.import_audio(
            str(original),
            "Market morning",
            place="Town square",
            tags=["voices", "market"],
            note="Owner recording.",
        )
        self.assertTrue(result["ok"])
        clip = result["clip"]
        self.assertIsNone(clip["seconds"])
        self.assertEqual(clip["sha256"], hashlib.sha256(self.wav_bytes).hexdigest())
        copied = self.root / clip["audio_file"]
        self.assertTrue(copied.is_file())
        self.assertEqual(copied.read_bytes(), self.wav_bytes)
        self.assertTrue(original.is_file())
        self.assertEqual(original.read_bytes(), before)

    def test_import_rejects_symlink_and_missing_file(self) -> None:
        library = SoundLibrary(self.root)
        original = self._wav("real.wav")
        link = self.source_dir / "link.wav"
        try:
            os.symlink(original, link)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(SoundError):
                library.import_audio(str(link), "Linked")
        with self.assertRaises(SoundError):
            library.import_audio(str(self.source_dir / "missing.wav"), "Missing")
        with self.assertRaises(SoundError):
            library.import_audio(str(original), "   ")

    def test_search_is_case_insensitive_across_fields(self) -> None:
        library = SoundLibrary(self.root)
        first = self._wav("one.wav", b"one-audio")
        second = self._wav("two.wav", b"two-audio")
        library.import_audio(
            str(first), "Rain on Tin", place="North roof", tags=["Rain", "Roof"], note="Evening storm"
        )
        library.import_audio(
            str(second), "Workshop Saw", place="Barn", tags=["tools"], note="Cold morning"
        )
        self.assertEqual([c["title"] for c in library.search("RAIN")], ["Rain on Tin"])
        self.assertEqual([c["title"] for c in library.search("barn")], ["Workshop Saw"])
        self.assertEqual([c["title"] for c in library.search("roof")], ["Rain on Tin"])
        self.assertEqual([c["title"] for c in library.search("evening")], ["Rain on Tin"])
        self.assertEqual(library.search(""), [])

    def test_play_with_fake_player_and_honest_fallback(self) -> None:
        library = SoundLibrary(self.root)
        original = self._wav("wind.wav")
        clip = library.import_audio(str(original), "Wind in pines")["clip"]
        seen = []

        def player(path, seconds=None):
            seen.append((path, seconds))
            return True, "Played locally."

        result = library.play(clip["id"], player=player)
        self.assertTrue(result["ok"])
        self.assertEqual(seen[0][0], str(self.root / clip["audio_file"]))
        fallback = library.play(
            clip["id"], player=lambda path, seconds=None: (False, f"No local audio player is set up. The file is at {path}")
        )
        self.assertFalse(fallback["ok"])
        self.assertIn("No local audio player is set up", fallback["message"])
        # Default path with no player installed gives the honest fallback.
        with mock.patch("offgrid.field_sound.shutil.which", return_value=None):
            default = library.play(clip["id"])
        self.assertFalse(default["ok"])
        self.assertIn("No local audio player is set up", default["message"])
        self.assertIn(clip["audio_file"].split("/")[-1], default["message"])

    def test_default_recorder_without_microphone_is_honest(self) -> None:
        with mock.patch("offgrid.voice.find_recorder", return_value=None):
            ok, audio, message = field_sound._default_recorder(1.0)
        self.assertFalse(ok)
        self.assertIsNone(audio)
        self.assertEqual(message, field_sound.NO_RECORDER_MESSAGE)
        library = SoundLibrary(self.root)
        library.enable(consent=True)
        with mock.patch("offgrid.voice.find_recorder", return_value=None):
            result = library.record("No mic")
        self.assertFalse(result["ok"])
        self.assertEqual(result["message"], field_sound.NO_RECORDER_MESSAGE)
        self.assertEqual(library.list_clips(), [])

    def test_session_persists_across_instances(self) -> None:
        first = SoundLibrary(self.root)
        first.enable(consent=True)
        original = self._wav("persist.wav")
        clip = first.import_audio(str(original), "Persisted clip")["clip"]
        second = SoundLibrary(self.root)
        self.assertTrue(second.status()["recording_enabled"])
        self.assertEqual(second.show(clip["id"])["title"], "Persisted clip")
        self.assertEqual(len(second.list_clips()), 1)

    def test_validation_and_tags(self) -> None:
        library = SoundLibrary(self.root)
        library.enable(consent=True)
        original = self._wav("valid.wav")
        with self.assertRaises(SoundError):
            library.record("Bad length", seconds="abc", recorder=lambda seconds: (True, self.wav_bytes, ""))
        with self.assertRaises(SoundError):
            library.record("Bad length", seconds=0)
        with self.assertRaises(SoundError):
            library.record("Bad length", seconds=9999, recorder=lambda seconds: (True, self.wav_bytes, ""))
        with self.assertRaises(SoundError):
            library.record("Too many tags", tags=[f"t{i}" for i in range(13)], recorder=lambda seconds: (True, self.wav_bytes, ""))
        with self.assertRaises(SoundError):
            library.show("missing")
        with self.assertRaises(SoundError):
            library.import_audio(str(original), "Long title " + "x" * 200)

    def test_cli_json_flow_and_exit_codes(self) -> None:
        code, out, _ = _run(["enable", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)  # consent required
        self.assertIn("consent", out.lower())
        code, out, _ = _run(["record", "--title", "Off", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 1, out)  # recording is off by default
        self.assertIn("recording is off", out.lower())
        code, out, _ = _run(["enable", "--consent", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["recording_enabled"])
        original = self._wav("cli.wav")
        code, out, _ = _run(
            [
                "import",
                "--file",
                str(original),
                "--title",
                "Rain on Tin",
                "--place",
                "North roof",
                "--tag",
                "rain",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        ident = json.loads(out)["clip"]["id"]
        code, out, _ = _run(["list", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(["search", "NORTH", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out, _ = _run(["show", ident, "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["title"], "Rain on Tin")
        code, out, _ = _run(["show", "missing", "--workspace", str(self.root)])
        self.assertEqual(code, 1)
        code, out, _ = _run(["status", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["recording_enabled"])

    def test_no_network_imports_in_module(self) -> None:
        source = Path(field_sound.__file__).read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from requests",
            "from socket",
            "from http",
        ):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
