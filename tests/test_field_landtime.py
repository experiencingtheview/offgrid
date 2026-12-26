"""Tests for the local Time Machine for Your Land (offgrid.field_landtime)."""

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

from offgrid import field_landtime
from offgrid.field_landtime import LandTime, LandTimeError


def _args(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    command = sub.add_parser("land-time")
    field_landtime.add_arguments(command)
    return parser.parse_args(["land-time"] + list(argv))


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_landtime.handle_cli(_args(argv))
    return code, out.getvalue(), err.getvalue()


class LandTimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.root = base / "ws"
        self.root.mkdir()
        self.source = base / "source"
        self.source.mkdir()
        self.now = [1_800_000_000.0]
        self.clock = lambda: self.now[0]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _enabled(self, **kwargs):
        journal = LandTime(self.root, clock=self.clock, **kwargs)
        journal.enable(consent=True)
        return journal

    def _media(self, name="frame.jpg", data=b"fake-jpeg-bytes"):
        path = self.source / name
        path.write_bytes(data)
        return path

    def test_event_cap_archives_overflow_instead_of_dropping(self) -> None:
        state_path = self.root / ".offgrid" / "field" / "landtime.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        seeded = [
            {
                "id": f"ev-{index:04d}",
                "title": f"Event {index}",
                "tags": [],
                "routine": False,
                "at": "2026-01-01T00:00:00Z",
            }
            for index in range(field_landtime.MAX_EVENTS + 3)
        ]
        state_path.write_text(
            json.dumps({"version": 1, "consent": True, "capture_enabled": True, "events": seeded}),
            encoding="utf-8",
        )
        journal = LandTime(self.root, clock=self.clock)
        self.assertEqual(len(journal.events()), field_landtime.MAX_EVENTS)
        archive = field_landtime._read_archive(self.root)
        self.assertEqual([row["id"] for row in archive], ["ev-0000", "ev-0001", "ev-0002"])
        self.assertEqual(journal.events()[0]["id"], "ev-0003")

    def test_enable_needs_consent_and_disable_revokes_capture(self) -> None:
        journal = LandTime(self.root, clock=self.clock)
        with self.assertRaises(LandTimeError) as ctx:
            journal.enable(consent=False)
        self.assertIn("consent", str(ctx.exception).lower())
        self.assertFalse(journal.status()["capture_enabled"])
        with self.assertRaises(LandTimeError):
            journal.capture("Before consent")
        status = journal.enable(consent=True)
        self.assertTrue(status["capture_enabled"])
        self.assertTrue(status["consent"])
        event = journal.capture("After consent", routine=True)
        self.assertEqual(event["title"], "After consent")
        journal.disable()
        self.assertFalse(journal.status()["capture_enabled"])
        self.assertFalse(journal.status()["consent"])
        with self.assertRaises(LandTimeError):
            journal.capture("After revoke")
        # Saved events remain after consent is revoked.
        self.assertEqual(len(journal.events()), 1)

    def test_capture_with_local_tagger_copies_media_and_keeps_original(self) -> None:
        calls = []

        def tagger(path, info):
            calls.append((path, info))
            return {"tags": ["Person", "Car", "person"]}

        journal = self._enabled(tagger=tagger)
        original = self._media("frame.jpg", b"image-one")
        before = hashlib.sha256(original.read_bytes()).hexdigest()
        event = journal.capture(
            "Driveway view",
            media=str(original),
            place="North gate",
            note="Morning check",
            tags=["OwnerTag"],
            at="2026-12-21T08:00:00Z",
        )
        self.assertEqual(event["tags"], ["ownertag", "person", "car"])
        self.assertEqual(event["tag_status"], "local_npu")
        self.assertIn("locally", event["tagger_message"].lower())
        self.assertEqual(event["sha256"], before)
        self.assertEqual(event["bytes"], len(b"image-one"))
        self.assertEqual(event["media_name"], "frame.jpg")
        self.assertTrue(event["media_file"].startswith(".offgrid/field/landtime/media/"))
        copied = self.root / event["media_file"]
        self.assertTrue(copied.is_file())
        self.assertEqual(copied.read_bytes(), b"image-one")
        # Original is untouched.
        self.assertTrue(original.is_file())
        self.assertEqual(original.read_bytes(), b"image-one")
        self.assertEqual(calls[0][0], str(copied))
        self.assertEqual(calls[0][1]["title"], "Driveway view")
        self.assertEqual(calls[0][1]["place"], "North gate")

    def test_capture_without_tagger_is_honest_and_metadata_only(self) -> None:
        journal = self._enabled()
        event = journal.capture("Wind in trees", routine=True, tags=["wind"])
        self.assertEqual(event["tags"], ["wind"])
        self.assertEqual(event["tag_status"], "unavailable")
        self.assertIn("No local NPU tagger", event["tagger_message"])
        self.assertIn("Nothing was sent to the cloud", event["tagger_message"])
        self.assertEqual(event["media_file"], "")
        self.assertEqual(event["bytes"], 0)

    def test_tagger_failure_and_empty_labels_are_honest(self) -> None:
        def bad_tagger(path, info):
            raise RuntimeError("NPU busy")

        journal = self._enabled(tagger=bad_tagger)
        event = journal.capture("Broken tagger", routine=False)
        self.assertEqual(event["tag_status"], "unavailable")
        self.assertIn("NPU busy", event["tagger_message"])

        def empty_tagger(path, info):
            return ["", "   "]

        journal2 = self._enabled(tagger=empty_tagger)
        event2 = journal2.capture("Empty labels", routine=False)
        self.assertEqual(event2["tag_status"], "local_npu")
        self.assertEqual(event2["tags"], [])

    def test_routine_flag_derivation(self) -> None:
        journal = self._enabled()
        derived = journal.capture("Quiet road", tags=["person", "car"], routine=None)
        self.assertTrue(derived["routine"])
        unusual = journal.capture("Strange light", tags=["person", "loud-metal"], routine=None)
        self.assertFalse(unusual["routine"])
        untagged = journal.capture("Unknown", routine=None)
        self.assertFalse(untagged["routine"])
        forced = journal.capture("Forced routine", tags=["unusual"], routine=True)
        self.assertTrue(forced["routine"])

    def test_cycle_archives_oldest_routine_and_keeps_non_routine(self) -> None:
        journal = self._enabled()
        journal.configure_keep(10)
        media = self._media("clip.jpg", b"media-bytes")
        non_routine_ids = []
        routine_ids = []
        for index in range(12):
            event = journal.capture(f"Routine {index}", routine=True, tags=["person"], media=str(media))
            routine_ids.append(event["id"])
        for index in range(3):
            event = journal.capture(f"Unusual {index}", routine=False, tags=["unusual"])
            non_routine_ids.append(event["id"])
        status = journal.status()
        self.assertEqual(status["routine_active"], 10)
        self.assertEqual(status["nonroutine_active"], 3)
        self.assertEqual(status["archived"], 2)
        active_ids = [row["id"] for row in journal.events()]
        self.assertEqual(active_ids[:2], routine_ids[2:4])
        self.assertNotIn(routine_ids[0], active_ids)
        self.assertNotIn(routine_ids[1], active_ids)
        for ident in non_routine_ids:
            self.assertIn(ident, active_ids)
        # Archived events can be shown and are marked archived.
        old = journal.show_event(routine_ids[0])
        self.assertTrue(old["archived"])
        self.assertEqual(old["title"], "Routine 0")
        # Original owner media still exists after cycling.
        self.assertTrue(media.is_file())
        self.assertEqual(media.read_bytes(), b"media-bytes")

    def test_archive_appends_and_survives_restart(self) -> None:
        journal = self._enabled()
        for index in range(15):
            journal.capture(f"Routine {index}", routine=True, tags=["wind"])
        result = journal.cycle(keep=10)
        self.assertEqual(result["moved"], 5)
        self.assertEqual(result["archived_total"], 5)
        archive_path = self.root / ".offgrid/field/landtime/archive.jsonl"
        first_lines = archive_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(first_lines), 5)
        restarted = LandTime(self.root, clock=self.clock)
        self.assertEqual(restarted.status()["archived"], 5)
        self.assertEqual(len(restarted.events()), 10)
        self.assertEqual(restarted.show_event(json.loads(first_lines[0])["id"])["title"], "Routine 0")
        # More cycling appends instead of replacing old archive rows.
        restarted.capture("Routine extra", routine=True, tags=["wind"])
        result2 = restarted.cycle(keep=10)
        self.assertEqual(result2["moved"], 1)
        self.assertEqual(result2["archived_total"], 6)
        lines = archive_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 6)
        self.assertEqual(lines[:5], first_lines)

    def test_cycle_keep_validation(self) -> None:
        journal = self._enabled()
        for bad in (9, 1001, True, "10"):
            with self.subTest(bad=bad):
                with self.assertRaises(LandTimeError):
                    journal.cycle(keep=bad)

    def test_search_is_case_insensitive_over_metadata_only(self) -> None:
        journal = self._enabled()
        media = self._media("secret.jpg", b"SECRETMEDIABYTES")
        first = journal.capture(
            "Tractor crossing",
            media=str(media),
            place="Lower wash",
            note="Near the culvert",
            tags=["vehicle"],
            routine=False,
            at="2026-12-21T07:30:00Z",
        )
        second = journal.capture("Dawn wind", tags=["wind", "leaves"], routine=True)
        self.assertEqual([row["id"] for row in journal.search_events("TRACTOR")], [first["id"]])
        self.assertEqual([row["id"] for row in journal.search_events("culvert")], [first["id"]])
        self.assertEqual([row["id"] for row in journal.search_events("leaves")], [second["id"]])
        self.assertEqual([row["id"] for row in journal.search_events("2026-12-21")], [first["id"]])
        self.assertEqual(journal.search_events(first["id"]), [first])
        # Media bytes are never searched.
        self.assertEqual(journal.search_events("SECRETMEDIABYTES"), [])
        self.assertEqual(journal.search_events("   "), [])

    def test_search_includes_archived_events(self) -> None:
        journal = self._enabled()
        for index in range(15):
            journal.capture(f"Routine {index}", routine=True, tags=["tree"])
        journal.cycle(keep=10)
        self.assertTrue(
            any(row["title"] == "Routine 1" and row["archived"] for row in journal.search_events("Routine 1"))
        )
        self.assertTrue(journal.search_events("Routine 0"))
        matches = journal.search_events("archived")
        self.assertEqual(len(matches), 5)
        self.assertTrue(all(row["archived"] for row in matches))
        self.assertEqual(journal.search_events("person"), [])

    def test_voice_search_with_local_listener_and_heard_text(self) -> None:
        journal = self._enabled(listener=lambda: (True, "tractor", "heard locally"))
        event = journal.capture("Tractor crossing", routine=False, tags=["vehicle"])
        result = journal.voice_search()
        self.assertTrue(result["ok"])
        self.assertEqual(result["query"], "tractor")
        self.assertEqual([row["id"] for row in result["results"]], [event["id"]])
        self.assertIn("metadata only", result["note"].lower())
        self.assertIn("not uploaded", result["note"].lower())
        # Dict listener form and explicit typed transcript form both work.
        dict_journal = self._enabled(listener=lambda: {"ok": True, "text": "wind", "message": "ok"})
        dict_journal.capture("Dawn wind", tags=["wind"], routine=True)
        self.assertEqual(len(dict_journal.voice_search()["results"]), 1)
        typed = journal.voice_search(heard="TRAC", listener=lambda: (_ for _ in ()).throw(AssertionError("called")))
        self.assertTrue(typed["ok"])
        self.assertEqual(len(typed["results"]), 1)

    def test_voice_search_missing_or_failing_listener_is_honest(self) -> None:
        journal = self._enabled(listener=lambda: (False, "", "microphone not available"))
        journal.capture("Anything", routine=True, tags=["wind"])
        missing = LandTime(self.root, clock=self.clock).voice_search()
        self.assertFalse(missing["ok"])
        self.assertIn("No local speech recognizer", missing["message"])
        self.assertEqual(missing["results"], [])
        failed = journal.voice_search()
        self.assertFalse(failed["ok"])
        self.assertIn("microphone not available", failed["message"])
        self.assertEqual(failed["results"], [])
        empty = LandTime(self.root, clock=self.clock, listener=lambda: {"ok": True, "text": ""}).voice_search()
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["results"], [])

    def test_media_validation_rejects_link_empty_and_missing(self) -> None:
        journal = self._enabled()
        empty = self._media("empty.jpg", b"")
        with self.assertRaises(LandTimeError):
            journal.capture("Empty media", media=str(empty), routine=True)
        with self.assertRaises(LandTimeError):
            journal.capture("Missing media", media=str(self.source / "nope.jpg"), routine=True)
        real = self._media("real.jpg", b"data")
        link = self.source / "link.jpg"
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(LandTimeError) as ctx:
                journal.capture("Linked media", media=str(link), routine=True)
            self.assertIn("symbolic link", str(ctx.exception))
        # Capture validation failures store nothing.
        with self.assertRaises(LandTimeError):
            journal.capture("   ", routine=True)
        with self.assertRaises(LandTimeError):
            journal.capture("Bad date", routine=True, at="not-a-date")
        with self.assertRaises(LandTimeError):
            journal.capture("Too many tags", routine=True, tags=[f"t{i}" for i in range(13)])
        self.assertEqual(journal.events(), [])
        with self.assertRaises(LandTimeError):
            journal.show_event("missing")

    def test_status_limits_privacy_sources_and_no_network_imports(self) -> None:
        journal = self._enabled()
        status = journal.status()
        self.assertEqual(status["keep"], 100)
        self.assertIn("injected local callback", status["limits"])
        self.assertIn("unencrypted", status["privacy_note"])
        data = journal.sources()
        self.assertEqual(data["sources"], [])
        self.assertIn("no safety claims", data["note"])
        text = Path(field_landtime.__file__).read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, text)
        # No real NPU or voice claims.
        self.assertIn("no real NPU hardware was tested", field_landtime.LIMITS)
        self.assertIn("No local NPU tagger", field_landtime.NO_TAGGER_MESSAGE)
        self.assertIn("No local speech recognizer", field_landtime.NO_LISTENER_MESSAGE)

    def test_cli_json_flow_and_exit_codes(self) -> None:
        code, out, _ = _run(["status", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["capture_enabled"])
        # Enable without consent fails as bad input.
        code, out, _ = _run(["enable", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 2, out)
        # Capture while off returns 1 with an honest message.
        code, out, _ = _run(["capture", "--title", "Off", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["ok"])

        code, out, _ = _run(["enable", "--consent", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["capture_enabled"])

        media = self._media("cli.jpg", b"cli-media")
        code, out, _ = _run(
            [
                "capture",
                "--title",
                "Tractor crossing",
                "--media",
                str(media),
                "--tag",
                "vehicle",
                "--routine",
                "no",
                "--at",
                "2026-12-21T09:00:00Z",
                "--json",
                "--workspace",
                str(self.root),
            ]
        )
        self.assertEqual(code, 0, out)
        event = json.loads(out)
        self.assertEqual(event["tag_status"], "unavailable")
        self.assertFalse(event["routine"])
        self.assertEqual(event["tags"], ["vehicle"])

        code, out, _ = _run(["list", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)

        code, out, _ = _run(["search", "TRACTOR", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(out)["results"]), 1)

        code, out, _ = _run(["show", event["id"], "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["title"], "Tractor crossing")

        # CLI has no speech recognizer; voice-search without --heard returns 1.
        code, out, _ = _run(["voice-search", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertIn("No local speech recognizer", json.loads(out)["message"])
        code, out, _ = _run(
            ["voice-search", "--heard", "tractor", "--json", "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        voice = json.loads(out)
        self.assertTrue(voice["ok"])
        self.assertEqual(len(voice["results"]), 1)

        for index in range(11):
            code, out, _ = _run(
                [
                    "capture",
                    "--title",
                    f"Routine {index}",
                    "--tag",
                    "wind",
                    "--routine",
                    "yes",
                    "--json",
                    "--workspace",
                    str(self.root),
                ]
            )
            self.assertEqual(code, 0, out)
        code, out, _ = _run(["cycle", "--keep", "10", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["moved"], 1)

        code, out, _ = _run(["sources", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["sources"], [])
        code, out, _ = _run(["disable", "--json", "--workspace", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["capture_enabled"])


if __name__ == "__main__":
    unittest.main()
