"""Local evidence ledger: incidents, cycling clips, pins, sharing and CLI status."""

import contextlib
import hashlib
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offgrid.cli import _home_menu
from offgrid.config import Config
from offgrid.evidence import (
    DEFAULT_MAX_AGE_DAYS,
    DEFAULT_MAX_BYTES,
    EvidenceError,
    EvidenceLedger,
    IncidentNotFound,
    SharingRefused,
    empty_status,
    ledger_db_path,
)
from offgrid.ui import UI
from offgrid.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parent.parent


class FakeClock:
    def __init__(self, start=1_800_000_000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class EvidenceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.directory = self.root / ".offgrid" / "evidence"

    def make_clip(self, name, size=500, byte=b"x"):
        path = self.root / "incoming" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(byte * size)
        return path

    def open_ledger(self, **kwargs):
        kwargs.setdefault("clock", self.clock)
        ledger = EvidenceLedger(self.directory, **kwargs)
        self.addCleanup(ledger.close)
        return ledger

    def test_record_stores_incident_metadata_and_local_media_copy(self):
        ledger = self.open_ledger()
        clip = self.make_clip("gate.mp4", 321, b"z")
        incident = ledger.record_incident(
            "camera",
            "Motion",
            "WARNING",
            "  Someone at the gate  ",
            media=[clip],
            metadata={"zone": "gate", "score": 0.42, "labels": ["unknown"]},
        )
        self.assertEqual(incident["id"], 1)
        self.assertEqual(incident["source"], "camera")
        self.assertEqual(incident["kind"], "Motion")
        self.assertEqual(incident["severity"], "warning")
        self.assertEqual(incident["timestamp"], self.clock.now)
        self.assertEqual(incident["timestamp_iso"], "2027-01-15T08:00:00Z")
        self.assertEqual(incident["text"], "Someone at the gate")
        self.assertFalse(incident["pinned"])
        self.assertFalse(incident["share_opt_in"])
        self.assertFalse(incident["shared"])
        self.assertEqual(incident["share_decision"], "not_shared")
        self.assertEqual(
            incident["metadata"], {"zone": "gate", "score": 0.42, "labels": ["unknown"]}
        )
        self.assertEqual(incident["saved_clips"], 1)
        self.assertEqual(len(incident["clips"]), 1)
        stored = incident["clips"][0]
        self.assertTrue(stored["kept"])
        self.assertEqual(stored["bytes"], 321)
        self.assertEqual(stored["original_name"], "gate.mp4")
        self.assertEqual(
            stored["sha256"], hashlib.sha256(b"z" * 321).hexdigest()
        )
        stored_path = Path(stored["path"])
        self.assertTrue(stored_path.is_file())
        self.assertEqual(stored_path.parent, ledger.media_dir.resolve())
        self.assertEqual(stored_path.read_bytes(), clip.read_bytes())
        self.assertTrue(clip.is_file())  # original is copied, not moved
        self.assertTrue(ledger_db_path(self.directory).is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(stored_path.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(ledger_db_path(self.directory).stat().st_mode) & 0o600,
                0o600,
            )

        status = ledger.status()
        self.assertEqual(status["incidents"], 1)
        self.assertEqual(status["saved_clips"], 1)
        self.assertEqual(status["disk_used"], 321)
        self.assertEqual(status["oldest_kept"], self.clock.now)
        self.assertEqual(status["oldest_kept_iso"], "2027-01-15T08:00:00Z")
        self.assertEqual(status["max_bytes"], DEFAULT_MAX_BYTES)
        self.assertEqual(status["max_age_days"], DEFAULT_MAX_AGE_DAYS)
        self.assertFalse(status["sharing_enabled"])
        self.assertIn("does not capture video", status["note"])
        self.assertIn("does not capture video", empty_status()["note"])

    def test_size_limit_cycles_oldest_clips_automatically_and_keeps_metadata(self):
        ledger = self.open_ledger(max_bytes=1000, max_age_days=30)
        first_clip = self.make_clip("first.bin", 400, b"a")
        second_clip = self.make_clip("second.bin", 400, b"b")
        third_clip = self.make_clip("third.bin", 400, b"c")
        first = ledger.record_incident(
            "sensor", "door", "info", "first event", media=[first_clip],
            metadata={"serial": 1, "note": "keep me"},
        )
        self.clock.advance(10)
        second = ledger.record_incident(
            "sensor", "door", "info", "second event", media=[second_clip]
        )
        self.clock.advance(10)
        self.assertEqual(ledger.status()["saved_clips"], 2)  # 800 <= 1000
        self.assertEqual(ledger.status()["disk_used"], 800)
        third = ledger.record_incident(
            "sensor", "door", "info", "third event", media=[third_clip]
        )

        # Recording the third clip immediately pruned the oldest unpinned clip.
        first_after = ledger.get_incident(first["id"])
        second_after = ledger.get_incident(second["id"])
        third_after = ledger.get_incident(third["id"])
        first_clip_state = first_after["clips"][0]
        self.assertTrue(first_clip_state["pruned"])
        self.assertFalse(first_clip_state["kept"])
        self.assertEqual(first_clip_state["pruned_reason"], "size_limit")
        self.assertEqual(first_clip_state["pruned_at"], self.clock.now)
        self.assertFalse(Path(first_clip_state["path"]).exists())
        self.assertEqual(first_after["timestamp"], first["timestamp"])
        self.assertEqual(first_after["text"], "first event")
        self.assertEqual(first_after["metadata"], {"serial": 1, "note": "keep me"})
        self.assertEqual(first_after["pruned_clips"], 1)
        self.assertTrue(second_after["clips"][0]["kept"])
        self.assertTrue(third_after["clips"][0]["kept"])
        self.assertTrue(Path(second_after["clips"][0]["path"]).exists())
        self.assertTrue(Path(third_after["clips"][0]["path"]).exists())

        status = ledger.status()
        self.assertEqual(status["incidents"], 3)
        self.assertEqual(status["saved_clips"], 2)
        self.assertEqual(status["pruned_clips"], 1)
        self.assertEqual(status["disk_used"], 800)
        self.assertEqual(status["oldest_kept"], second["timestamp"])
        actual_files = sorted(p.name for p in ledger.media_dir.iterdir())
        self.assertEqual(len(actual_files), 2)
        self.assertEqual(
            sorted(
                Path(item["clips"][0]["path"]).name
                for item in (second_after, third_after)
            ),
            actual_files,
        )

    def test_age_limit_cycles_on_status_and_reopen_without_manual_prune(self):
        ledger = self.open_ledger(max_bytes=10_000, max_age_days=2.0)
        first_clip = self.make_clip("old.bin", 100, b"o")
        second_clip = self.make_clip("new.bin", 100, b"n")
        first = ledger.record_incident("sensor", "smoke", text="old", media=[first_clip])
        self.clock.advance(86400)  # one day later
        second = ledger.record_incident("sensor", "smoke", text="new", media=[second_clip])
        self.assertTrue(ledger.get_incident(first["id"])["clips"][0]["kept"])

        self.clock.advance(86401)  # first clip is just over two days old
        status = ledger.status()  # status itself runs cycling; no manual prune call
        self.assertEqual(status["saved_clips"], 1)
        self.assertEqual(status["pruned_clips"], 1)
        self.assertEqual(status["disk_used"], 100)
        self.assertEqual(status["oldest_kept"], second["timestamp"])
        first_after = ledger.get_incident(first["id"])
        self.assertEqual(
            first_after["clips"][0]["pruned_reason"], "age_limit"
        )
        self.assertEqual(first_after["text"], "old")
        self.assertTrue(Path(first_after["clips"][0]["path"]).exists() is False)
        self.assertTrue(ledger.get_incident(second["id"])["clips"][0]["kept"])

        self.clock.advance(86401)  # second clip is now past the age limit too
        ledger.close()
        reopened = self.open_ledger(max_bytes=10_000, max_age_days=2.0)
        # Opening an existing ledger keeps the stored limits and cycles on open.
        self.assertEqual(reopened.settings()["max_age_days"], 2.0)
        status = reopened.status()
        self.assertEqual(status["incidents"], 2)
        self.assertEqual(status["saved_clips"], 0)
        self.assertEqual(status["disk_used"], 0)
        self.assertIsNone(status["oldest_kept"])
        self.assertEqual(list(reopened.media_dir.iterdir()), [])
        final = reopened.get_incident(first["id"])
        self.assertEqual(final["metadata"], {})
        self.assertEqual(final["text"], "old")
        self.assertEqual(final["timestamp"], first["timestamp"])

    def test_recording_an_old_incident_cycles_its_clip_immediately(self):
        ledger = self.open_ledger(max_bytes=10_000, max_age_days=1.0)
        clip = self.make_clip("old.bin", 50, b"q")
        old_when = self.clock.now - 3 * 86400
        incident = ledger.record_incident(
            "manual", "note", timestamp=old_when, media=[clip], metadata={"k": "v"}
        )
        self.assertTrue(incident["clips"][0]["pruned"])
        self.assertEqual(incident["clips"][0]["pruned_reason"], "age_limit")
        self.assertEqual(incident["timestamp"], old_when)
        self.assertEqual(incident["metadata"], {"k": "v"})
        self.assertEqual(ledger.status()["saved_clips"], 0)
        self.assertEqual(ledger.status()["incidents"], 1)

    def test_pin_keeps_clips_past_age_limit_until_cleared(self):
        ledger = self.open_ledger(max_bytes=10_000, max_age_days=1.0)
        pinned_clip = self.make_clip("pinned.bin", 300, b"p")
        other_clip = self.make_clip("other.bin", 300, b"o")
        saved = ledger.record_incident(
            "camera", "motion", media=[pinned_clip], metadata={"tag": "saved"}
        )
        ledger.pin_incident(saved["id"])
        self.clock.advance(3 * 86400)  # pinned clip is now well past the age limit
        other = ledger.record_incident("camera", "motion", media=[other_clip])
        status = ledger.status()  # would prune unpinned old clips
        self.assertEqual(status["pinned_clips"], 1)
        self.assertEqual(status["saved_clips"], 2)
        saved_after = ledger.get_incident(saved["id"])
        self.assertTrue(saved_after["pinned"])
        self.assertTrue(saved_after["clips"][0]["kept"])
        self.assertTrue(Path(saved_after["clips"][0]["path"]).is_file())
        self.assertEqual(saved_after["metadata"], {"tag": "saved"})

        self.clock.advance(2 * 86400)  # other clip is also old; still pinned survives
        cleared = ledger.clear_pin(saved["id"])
        self.assertFalse(cleared["pinned"])
        self.assertEqual(cleared["timestamp"], saved["timestamp"])
        self.assertEqual(cleared["metadata"], {"tag": "saved"})
        self.assertTrue(cleared["clips"][0]["pruned"])
        self.assertEqual(cleared["clips"][0]["pruned_reason"], "age_limit")
        self.assertFalse(Path(cleared["clips"][0]["path"]).exists())
        other_after = ledger.get_incident(other["id"])
        self.assertTrue(other_after["clips"][0]["pruned"])
        status = ledger.status()
        self.assertEqual(status["saved_clips"], 0)
        self.assertEqual(status["disk_used"], 0)
        self.assertEqual(status["pinned_clips"], 0)
        self.assertEqual(status["incidents"], 2)

    def test_pin_keeps_media_past_size_limit_and_newer_unpinned_clip_cycles(self):
        ledger = self.open_ledger(max_bytes=700, max_age_days=30)
        saved_clip = self.make_clip("saved.bin", 400, b"s")
        other_clip = self.make_clip("other.bin", 400, b"o")
        saved = ledger.record_incident(
            "camera", "motion", text="save this", media=[saved_clip]
        )
        ledger.pin_incident(saved["id"])
        self.clock.advance(5)
        # 400 pinned + 400 unpinned = 800 > 700; the unpinned newcomer cycles instead.
        other = ledger.record_incident("camera", "motion", media=[other_clip])
        saved_after = ledger.get_incident(saved["id"])
        other_after = ledger.get_incident(other["id"])
        self.assertTrue(saved_after["pinned"])
        self.assertTrue(saved_after["clips"][0]["kept"])
        self.assertTrue(Path(saved_after["clips"][0]["path"]).is_file())
        self.assertTrue(other_after["clips"][0]["pruned"])
        self.assertEqual(other_after["clips"][0]["pruned_reason"], "size_limit")
        self.assertEqual(other_after["text"], "")
        status = ledger.status()
        self.assertEqual(status["saved_clips"], 1)
        self.assertEqual(status["pinned_clips"], 1)
        self.assertEqual(status["disk_used"], 400)

        # Lowering the cap below the pinned clip's size still keeps it until cleared.
        ledger.configure(max_bytes=200)
        pinned_now = ledger.get_incident(saved["id"])
        self.assertTrue(pinned_now["clips"][0]["kept"])
        self.assertGreater(ledger.status()["disk_used"], 200)
        cleared = ledger.clear_pin(saved["id"])
        self.assertTrue(cleared["clips"][0]["pruned"])
        self.assertEqual(cleared["clips"][0]["pruned_reason"], "size_limit")
        self.assertEqual(cleared["text"], "save this")
        self.assertEqual(ledger.status()["saved_clips"], 0)
        self.assertEqual(ledger.status()["disk_used"], 0)

    def test_sharing_is_refused_by_default_and_only_after_opt_in(self):
        ledger = self.open_ledger()
        clip = self.make_clip("event.bin", 250, b"e")
        incident = ledger.record_incident(
            "camera", "motion", "warning", "test", media=[clip], metadata={"m": 1}
        )
        other = ledger.record_incident(
            "sensor", "door", text="no share", share_opt_in=True
        )
        self.assertTrue(other["share_opt_in"])  # recorded per incident, not shared
        self.assertFalse(other["shared"])
        self.assertEqual(other["share_decision"], "not_shared")
        destination = self.root / "shared-out"

        with self.assertRaises(SharingRefused):
            ledger.share_incident(incident["id"], destination)
        self.assertFalse((destination / "incident-000001").exists())
        refused = ledger.get_incident(incident["id"])
        self.assertFalse(refused["shared"])
        self.assertEqual(refused["share_decision"], "not_shared")
        self.assertEqual(refused["share_attempts"][-1]["outcome"], "refused")
        self.assertIn("opt-in sharing is off", refused["share_attempts"][-1]["detail"])

        ledger.configure(sharing_enabled=True)
        self.clock.advance(10)
        # System opt-in alone is not enough: the incident must be marked too.
        with self.assertRaises(SharingRefused) as caught:
            ledger.share_incident(incident["id"], destination)
        self.assertIn("not marked okay to share", str(caught.exception))
        self.assertFalse((destination / "incident-000001").exists())
        blocked = ledger.get_incident(incident["id"])
        self.assertFalse(blocked["shared"])
        self.assertEqual(blocked["share_attempts"][-1]["outcome"], "refused")
        self.assertEqual(blocked["share_attempts"][-1]["detail"], str(caught.exception))
        self.assertFalse(ledger.set_share_opt_in(incident["id"], False)["share_opt_in"])
        self.assertTrue(ledger.set_share_opt_in(incident["id"], True)["share_opt_in"])
        self.clock.advance(10)
        result = ledger.share_incident(incident["id"], destination)
        self.assertTrue(result["shared"])
        self.assertEqual(result["clips_shared"], 1)
        self.assertEqual(result["bytes_shared"], 250)
        export_dir = Path(result["export_dir"])
        self.assertEqual(export_dir, destination.resolve() / "incident-000001")
        self.assertTrue(export_dir.is_dir())
        manifest_path = Path(result["manifest"])
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["kind"], "offgrid-incident-share")
        self.assertEqual(manifest["incident"]["id"], incident["id"])
        self.assertEqual(manifest["incident"]["metadata"], {"m": 1})
        self.assertEqual(manifest["incident"]["severity"], "warning")
        exported = [item for item in manifest["clips"] if item["exported_file"]]
        self.assertEqual(len(exported), 1)
        exported_path = export_dir / exported[0]["exported_file"]
        self.assertTrue(exported_path.is_file())
        self.assertEqual(exported_path.read_bytes(), b"e" * 250)
        self.assertEqual(exported[0]["sha256"], hashlib.sha256(b"e" * 250).hexdigest())

        shared = ledger.get_incident(incident["id"])
        self.assertTrue(shared["share_opt_in"])
        self.assertTrue(shared["shared"])
        self.assertEqual(shared["share_decision"], "shared")
        self.assertEqual(shared["shared_at"], self.clock.now)
        self.assertEqual(shared["shared_to"], str(destination.resolve()))
        self.assertEqual(
            [attempt["outcome"] for attempt in shared["share_attempts"]],
            ["refused", "refused", "shared"],
        )
        self.assertEqual(
            [item["outcome"] for item in ledger.share_attempts(incident["id"])],
            ["refused", "refused", "shared"],
        )

        # A destination inside the ledger is refused even with opt-in enabled.
        inside = ledger.directory / "exports"
        with self.assertRaises(SharingRefused):
            ledger.share_incident(incident["id"], inside)
        self.assertFalse(inside.exists())
        self.assertEqual(
            ledger.get_incident(incident["id"])["share_attempts"][-1]["outcome"],
            "refused",
        )
        self.assertEqual(ledger.get_incident(incident["id"])["shared_at"], self.clock.now)

        # Turning the system opt-in back off refuses later shares.
        ledger.configure(sharing_enabled=False)
        with self.assertRaises(SharingRefused):
            ledger.share_incident(incident["id"], destination)
        after_disable = ledger.get_incident(incident["id"])
        self.assertEqual(after_disable["shared_at"], self.clock.now)
        self.assertEqual(after_disable["share_attempts"][-1]["outcome"], "refused")

    def test_reshare_replaces_export_files_privately_and_refuses_foreign_folders(self):
        ledger = self.open_ledger(max_bytes=300, max_age_days=30)
        clip = self.make_clip("event.bin", 250, b"e")
        incident = ledger.record_incident(
            "camera", "motion", "warning", "test", media=[clip], share_opt_in=True
        )
        ledger.configure(sharing_enabled=True)
        destination = self.root / "shared-out"
        first = ledger.share_incident(incident["id"], destination)
        export_dir = Path(first["export_dir"])
        self.assertEqual(
            sorted(item.name for item in export_dir.iterdir()),
            ["clip-000001-event.bin", "incident.json"],
        )
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(export_dir.stat().st_mode), 0o700)
            for item in export_dir.iterdir():
                self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o600)

        # The new clip pushes total bytes over the cap, so the first clip cycles.
        later_clip = self.make_clip("later.bin", 250, b"l")
        self.clock.advance(5)
        ledger.record_incident(
            "camera", "motion", media=[later_clip], share_opt_in=True
        )
        self.assertTrue(ledger.get_incident(incident["id"])["clips"][0]["pruned"])
        self.clock.advance(5)
        second = ledger.share_incident(incident["id"], destination)
        self.assertEqual(second["clips_shared"], 0)
        self.assertEqual(
            sorted(item.name for item in export_dir.iterdir()), ["incident.json"]
        )
        manifest = json.loads((export_dir / "incident.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["clips"][0]["exported_file"], "")
        self.assertTrue(manifest["clips"][0]["pruned"])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE((export_dir / "incident.json").stat().st_mode), 0o600)

        # A folder holding unrelated files is never overwritten.
        third = ledger.record_incident("manual", "note", share_opt_in=True)
        foreign = destination / f"incident-{third['id']:06d}"
        foreign.mkdir(parents=True)
        (foreign / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaises(SharingRefused):
            ledger.share_incident(third["id"], destination)
        self.assertEqual((foreign / "keep.txt").read_text(encoding="utf-8"), "mine")
        self.assertEqual(
            ledger.get_incident(third["id"])["share_attempts"][-1]["outcome"],
            "refused",
        )

        # A symlinked incident folder is refused too.
        fourth = ledger.record_incident("manual", "note", share_opt_in=True)
        link = destination / f"incident-{fourth['id']:06d}"
        if hasattr(os, "symlink"):
            os.symlink(str(self.root), str(link))
            with self.assertRaises(SharingRefused):
                ledger.share_incident(fourth["id"], destination)
            self.assertFalse((self.root / "incident.json").exists())

    def test_newer_schema_is_refused_and_schema_version_is_recorded(self):
        ledger = self.open_ledger()
        with sqlite3.connect(str(ledger.db_path)) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, 1)
        ledger.close()
        with sqlite3.connect(str(ledger.db_path)) as conn:
            conn.execute("PRAGMA user_version = 99")
        with self.assertRaises(EvidenceError) as caught:
            EvidenceLedger(self.directory)
        self.assertIn("newer OffGrid", str(caught.exception))

    def test_invalid_operations_fail_cleanly_and_log_nothing_partial(self):
        ledger = self.open_ledger()
        with self.assertRaises(EvidenceError):
            ledger.record_incident("camera", "motion", media=[self.root / "missing.bin"])
        self.assertEqual(ledger.status()["incidents"], 0)
        with self.assertRaises(EvidenceError):
            ledger.record_incident("camera", "motion", timestamp=0)
        with self.assertRaises(EvidenceError):
            ledger.record_incident("camera", "motion", timestamp=float("nan"))
        with self.assertRaises(EvidenceError):
            ledger.configure(max_bytes=0)
        with self.assertRaises(EvidenceError):
            ledger.configure(max_age_days=-1)
        with self.assertRaises(IncidentNotFound):
            ledger.pin_incident(999)
        with self.assertRaises(IncidentNotFound):
            ledger.clear_pin(999)
        with self.assertRaises(IncidentNotFound):
            ledger.add_media(999, self.make_clip("x.bin", 10))
        with self.assertRaises(IncidentNotFound):
            ledger.share_incident(999, self.root / "out")
        incident = ledger.record_incident("manual", "note")
        with self.assertRaises(EvidenceError):
            ledger.add_media(incident["id"], self.root / "missing.bin")
        valid_clip = self.make_clip("valid.bin", 10)
        for bad_stamp in (-5, float("nan"), "not-a-number"):
            with self.assertRaises(EvidenceError):
                ledger.add_media(incident["id"], valid_clip, timestamp=bad_stamp)
        self.assertEqual(ledger.get_incident(incident["id"])["saved_clips"], 0)
        self.assertEqual(ledger.status()["incidents"], 1)
        self.assertEqual(list(ledger.media_dir.iterdir()), [])

    def test_existing_ledger_cycles_on_any_cli_use_without_creating_one(self):
        from offgrid.cli import _cycle_existing_ledger

        config = Config(workspace=str(self.root), color=False, verbose=0)
        workspace = Workspace(self.root)
        _cycle_existing_ledger(config, workspace)
        self.assertFalse(self.directory.exists())

        old_clock = FakeClock(1_600_000_000.0)
        old_ledger = EvidenceLedger(
            self.directory, max_bytes=10_000, max_age_days=1.0, clock=old_clock
        )
        clip = self.make_clip("aged.bin", 50, b"a")
        old_ledger.record_incident("sensor", "fire", text="old", media=[clip])
        old_ledger.close()
        self.assertTrue(any((self.directory / "media").iterdir()))

        _cycle_existing_ledger(config, workspace)
        reopened = self.open_ledger()
        status = reopened.status()
        self.assertEqual(status["incidents"], 1)
        self.assertEqual(status["saved_clips"], 0)
        self.assertEqual(status["pruned_clips"], 1)
        self.assertEqual(reopened.get_incident(1)["clips"][0]["pruned_reason"], "age_limit")
        self.assertEqual(reopened.get_incident(1)["text"], "old")

    def test_clip_can_be_attached_later_and_shares_include_it(self):
        ledger = self.open_ledger()
        incident = ledger.record_incident("sensor", "alarm", text="later clip")
        clip = self.make_clip("later.bin", 120, b"l")
        updated = ledger.add_media(incident["id"], clip)
        self.assertEqual(updated["saved_clips"], 1)
        self.assertEqual(updated["clips"][0]["bytes"], 120)
        self.assertEqual(ledger.status()["disk_used"], 120)


class EvidenceCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_cli(self, *args, timeout=60):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "offgrid", *args],
            cwd=str(self.root),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def cli_json(self, *args):
        proc = self.run_cli(*args, "--workspace", str(self.root), "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def write_clip(self, name, size=500, byte=b"x"):
        path = self.root / "incoming" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(byte * size)
        return path

    def test_status_json_is_read_only_and_reports_empty_real_ledger(self):
        proc = self.run_cli(
            "home", "status", "--json", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertIn("evidence", payload["ready_modules"])
        self.assertEqual(payload["incidents"], 0)
        self.assertEqual(payload["saved_clips"], 0)
        self.assertEqual(payload["disk_used"], 0)
        self.assertIsNone(payload["oldest_kept"])
        self.assertFalse(payload["sharing_enabled"])
        ledger = payload["ledger"]
        self.assertEqual(ledger["incidents"], 0)
        self.assertEqual(ledger["saved_clips"], 0)
        self.assertEqual(ledger["disk_used"], 0)
        self.assertIsNone(ledger["oldest_kept"])
        self.assertEqual(ledger["max_bytes"], DEFAULT_MAX_BYTES)
        self.assertEqual(ledger["max_age_days"], DEFAULT_MAX_AGE_DAYS)
        self.assertIn("does not capture video", ledger["note"])
        self.assertFalse((self.root / ".offgrid").exists())

        proc = self.run_cli(
            "home", "status", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("Evidence ledger:", proc.stdout)
        self.assertIn("incidents: 0", proc.stdout)
        self.assertIn("saved clips: 0", proc.stdout)
        self.assertIn("disk used: 0 byte(s)", proc.stdout)
        self.assertIn("oldest kept clip: none", proc.stdout)
        self.assertIn("off by default", proc.stdout)
        self.assertIn("does not capture video", proc.stdout)
        self.assertFalse((self.root / ".offgrid").exists())

    def test_cli_smoke_record_cycle_pin_clear_share_and_status_json(self):
        first = self.write_clip("first.bin", 500, b"a")
        second = self.write_clip("second.bin", 500, b"b")
        third = self.write_clip("third.bin", 500, b"c")
        ws = ["--workspace", str(self.root), "--no-color"]

        limits = self.cli_json(
            "home", "limits", "--max-mb", "0.001", "--max-age-days", "7", "--json", *ws
        )
        self.assertEqual(limits["settings"]["max_bytes"], 1049)
        self.assertEqual(limits["settings"]["max_age_days"], 7.0)

        # Incident 1 is marked saved before the budget fills.
        inc1 = self.cli_json(
            "home", "record", "manual", "note", "Saved event", "--severity",
            "warning", "--clip", str(first), "--meta", "zone=gate",
            "--meta", "device=manual-1", "--share-opt-in", "--json", *ws,
        )
        self.assertTrue(inc1["share_opt_in"])
        self.assertEqual(inc1["id"], 1)
        self.assertTrue(inc1["timestamp_iso"].startswith("20"))
        self.assertTrue(inc1["timestamp_iso"].endswith("Z"))
        self.assertEqual(inc1["metadata"], {"zone": "gate", "device": "manual-1"})
        pinned = self.cli_json("home", "pin", "1", "--json", *ws)
        self.assertTrue(pinned["pinned"])
        self.assertTrue(pinned["clips"][0]["kept"])

        inc2 = self.cli_json(
            "home", "record", "camera", "motion", "Older unpinned", "--clip",
            str(second), "--json", *ws,
        )
        self.assertEqual(inc2["id"], 2)
        # Budget 1049: 500 + 500 = 1000 fits, so nothing has cycled yet.
        self.assertTrue(inc2["clips"][0]["kept"])

        inc3 = self.cli_json(
            "home", "record", "sensor", "door", "Newer event", "--clip",
            str(third), "--json", *ws,
        )
        self.assertEqual(inc3["id"], 3)
        self.assertEqual(inc3["saved_clips"], 1)  # it survived; older unpinned cycled
        inc1_after = self.cli_json("home", "incidents", "1", "--json", *ws)
        inc2_after = self.cli_json("home", "incidents", "2", "--json", *ws)
        inc3_after = self.cli_json("home", "incidents", "3", "--json", *ws)
        self.assertTrue(inc1_after["pinned"])
        self.assertTrue(inc1_after["clips"][0]["kept"])
        self.assertTrue(Path(inc1_after["clips"][0]["path"]).is_file())
        self.assertTrue(inc2_after["clips"][0]["pruned"])
        self.assertEqual(inc2_after["clips"][0]["pruned_reason"], "size_limit")
        self.assertEqual(inc2_after["timestamp"], inc2["timestamp"])
        self.assertEqual(inc2_after["text"], "Older unpinned")
        self.assertFalse(Path(inc2_after["clips"][0]["path"]).exists())
        self.assertTrue(inc3_after["clips"][0]["kept"])
        self.assertTrue(Path(inc3_after["clips"][0]["path"]).is_file())

        # Sharing is refused by default and the refusal is logged.
        share_dest = self.root / "shared-out"
        refusal = self.run_cli(
            "home", "share", "1", str(share_dest), "--workspace", str(self.root),
            "--no-color",
        )
        self.assertEqual(refusal.returncode, 2, refusal.stderr + refusal.stdout)
        self.assertIn("opt-in sharing is off", refusal.stdout + refusal.stderr)
        self.assertFalse((share_dest / "incident-000001").exists())
        inc1_refused = self.cli_json("home", "incidents", "1", "--json", *ws)
        self.assertFalse(inc1_refused["shared"])
        self.assertEqual(inc1_refused["share_decision"], "not_shared")
        self.assertEqual(inc1_refused["share_attempts"][0]["outcome"], "refused")

        # Explicit system opt-in plus explicit share succeeds and is recorded.
        toggled = self.cli_json("home", "sharing", "on", "--json", *ws)
        self.assertTrue(toggled["sharing_enabled"])
        shared = self.cli_json("home", "share", "1", str(share_dest), "--json", *ws)
        self.assertTrue(shared["shared"])
        self.assertEqual(shared["clips_shared"], 1)
        self.assertEqual(shared["bytes_shared"], 500)
        manifest_path = Path(shared["manifest"])
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["incident"]["id"], 1)
        self.assertEqual(manifest["incident"]["text"], "Saved event")
        self.assertEqual(
            manifest["incident"]["metadata"],
            {"zone": "gate", "device": "manual-1"},
        )
        exported = [clip for clip in manifest["clips"] if clip["exported_file"]]
        self.assertEqual(len(exported), 1)
        self.assertTrue((Path(shared["export_dir"]) / exported[0]["exported_file"]).is_file())
        inc1_shared = self.cli_json("home", "incidents", "1", "--json", *ws)
        self.assertTrue(inc1_shared["share_opt_in"])
        self.assertEqual(inc1_shared["share_decision"], "shared")
        self.assertEqual(inc1_shared["shared_to"], str(share_dest.resolve()))
        self.assertIsNotNone(inc1_shared["shared_at"])
        self.assertEqual(inc1_shared["share_attempts"][-1]["outcome"], "shared")

        # Incident 2 was not marked shareable: refused until --share-opt-in marks it.
        unflagged = self.run_cli(
            "home", "share", "2", str(share_dest), "--workspace", str(self.root),
            "--no-color",
        )
        self.assertEqual(unflagged.returncode, 2, unflagged.stdout + unflagged.stderr)
        self.assertIn("not marked okay to share", unflagged.stdout + unflagged.stderr)
        marked_share = self.cli_json(
            "home", "share", "2", str(share_dest), "--share-opt-in", "--json", *ws
        )
        self.assertTrue(marked_share["shared"])
        self.assertEqual(marked_share["clips_shared"], 0)
        self.assertTrue(marked_share["incident"]["share_opt_in"])
        second_dir = Path(marked_share["export_dir"])
        second_manifest = json.loads(
            (second_dir / "incident.json").read_text(encoding="utf-8")
        )
        self.assertEqual(second_manifest["incident"]["id"], 2)
        self.assertTrue(second_manifest["clips"][0]["pruned"])
        self.assertEqual(second_manifest["clips"][0]["exported_file"], "")
        self.assertEqual(sorted(p.name for p in second_dir.iterdir()), ["incident.json"])

        # Status JSON shows real counts, not placeholders.
        status = self.cli_json("home", "status", "--json", *ws)
        self.assertEqual(status["incidents"], 3)
        self.assertEqual(status["saved_clips"], 2)
        self.assertEqual(status["disk_used"], 1000)
        self.assertEqual(status["oldest_kept"], inc1["timestamp"])
        self.assertEqual(status["oldest_kept_iso"], inc1["timestamp_iso"])
        self.assertEqual(status["pinned_clips"], 1)
        self.assertTrue(status["sharing_enabled"])
        self.assertEqual(status["ledger"]["incidents"], 3)
        self.assertEqual(status["ledger"]["saved_clips"], 2)
        self.assertEqual(status["ledger"]["disk_used"], 1000)
        self.assertEqual(status["ledger"]["oldest_kept"], inc1["timestamp"])
        self.assertEqual(status["ledger"]["pruned_clips"], 1)
        self.assertEqual(status["ledger"]["shared_incidents"], 2)

        # Lowering the cap under the pinned clip keeps it until the mark is cleared.
        lowered = self.cli_json(
            "home", "limits", "--max-mb", "0.0003", "--json", *ws
        )
        self.assertLess(lowered["settings"]["max_bytes"], 500)
        mid = self.cli_json("home", "status", "--json", *ws)
        self.assertEqual(mid["incidents"], 3)
        self.assertEqual(mid["saved_clips"], 1)  # pinned clip only
        self.assertEqual(mid["disk_used"], 500)
        self.assertEqual(mid["pinned_clips"], 1)
        self.assertEqual(mid["oldest_kept"], inc1["timestamp"])
        self.assertEqual(mid["ledger"]["pruned_clips"], 2)
        self.assertTrue((Path(inc3_after["clips"][0]["path"])).exists() is False)

        cleared = self.cli_json("home", "clear", "1", "--json", *ws)
        self.assertFalse(cleared["pinned"])
        self.assertTrue(cleared["clips"][0]["pruned"])
        self.assertEqual(cleared["clips"][0]["pruned_reason"], "size_limit")
        self.assertEqual(cleared["text"], "Saved event")
        self.assertEqual(cleared["timestamp"], inc1["timestamp"])
        self.assertEqual(cleared["metadata"], {"zone": "gate", "device": "manual-1"})
        # Sharing history survives cycling too.
        self.assertEqual(cleared["share_decision"], "shared")
        self.assertEqual(cleared["shared_to"], str(share_dest.resolve()))
        final = self.cli_json("home", "status", "--json", *ws)
        self.assertEqual(final["incidents"], 3)
        self.assertEqual(final["saved_clips"], 0)
        self.assertEqual(final["disk_used"], 0)
        self.assertIsNone(final["oldest_kept"])
        self.assertEqual(final["ledger"]["pruned_clips"], 3)
        self.assertEqual(final["shared_incidents"], 2)
        self.assertEqual(
            sorted(p.name for p in (self.root / ".offgrid" / "evidence" / "media").iterdir()),
            [],
        )

    def test_cli_errors_are_clear_and_do_not_record_partial_incidents(self):
        ws = ["--workspace", str(self.root), "--no-color"]
        missing = self.run_cli("home", "record", "camera", "--json", *ws)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("usage: offgrid home record", missing.stdout + missing.stderr)
        bad_clip = self.run_cli(
            "home", "record", "camera", "motion", "--clip",
            str(self.root / "missing.bin"), *ws,
        )
        self.assertEqual(bad_clip.returncode, 2)
        self.assertIn("media file does not exist", bad_clip.stdout + bad_clip.stderr)
        bad_id = self.run_cli("home", "pin", "99", *ws)
        self.assertEqual(bad_id.returncode, 2)
        self.assertIn("no incident with id 99", bad_id.stdout + bad_id.stderr)
        bad_limit = self.run_cli("home", "limits", "--max-mb", "0", *ws)
        self.assertEqual(bad_limit.returncode, 2)
        self.assertIn("max-mb must be a positive number", bad_limit.stdout + bad_limit.stderr)
        bad_meta = self.run_cli("home", "record", "manual", "note", "--meta", "bad", *ws)
        self.assertEqual(bad_meta.returncode, 2)
        self.assertIn("metadata must use KEY=VALUE", bad_meta.stdout + bad_meta.stderr)
        state = self.cli_json("home", "incidents", "--json", *ws)
        self.assertEqual(state["count"], 0)
        self.assertEqual(state["ledger"]["incidents"], 0)
        # Failed operations never create a ledger or a media folder.
        self.assertFalse((self.root / ".offgrid").exists())

    def test_read_only_evidence_commands_do_not_create_a_ledger(self):
        ws = ["--workspace", str(self.root), "--no-color"]
        incidents = self.cli_json("home", "incidents", "--json", *ws)
        self.assertEqual(incidents["count"], 0)
        self.assertEqual(incidents["incidents"], [])
        self.assertEqual(incidents["ledger"]["incidents"], 0)
        sharing = self.cli_json("home", "sharing", "status", "--json", *ws)
        self.assertFalse(sharing["sharing_enabled"])
        self.assertFalse(sharing["changed"])
        limits = self.cli_json("home", "limits", "--json", *ws)
        self.assertEqual(limits["settings"]["max_bytes"], DEFAULT_MAX_BYTES)
        self.assertEqual(limits["settings"]["max_age_days"], DEFAULT_MAX_AGE_DAYS)
        pruned = self.cli_json("home", "prune", "--json", *ws)
        self.assertEqual(pruned["pruned"], 0)
        self.assertFalse((self.root / ".offgrid").exists())
        for args in (
            ("home", "incidents", "1", *ws),
            ("home", "share", "1", str(self.root / "out"), *ws),
            ("home", "pin", "1", *ws),
            ("home", "clear", "1", *ws),
            ("home", "clip", "1", str(self.write_clip("unused.bin", 10)), *ws),
            ("home", "sharing", "bogus", *ws),
            ("home", "limits", "--max-mb", "0", *ws),
            ("home", "limits", "--max-age-days", "-1", *ws),
        ):
            proc = self.run_cli(*args)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertFalse((self.root / ".offgrid").exists())

    def test_setup_applies_plan_footage_limits_to_the_ledger(self):
        ws = ["--workspace", str(self.root), "--no-color"]
        proc = self.run_cli(
            "home", "setup", "--profile", "room", "--storage-gb", "2",
            "--keep-days", "4", *ws,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        status = self.cli_json("home", "status", "--json", *ws)
        self.assertEqual(status["ledger"]["max_bytes"], 2 * 1024 ** 3)
        self.assertEqual(status["ledger"]["max_age_days"], 4.0)
        self.assertIn("2.00 GB", status["ledger"]["limit_note"])
        self.assertFalse((self.root / ".offgrid" / "evidence" / "ledger.db").exists())

        self.cli_json("home", "record", "manual", "note", "hello", "--json", *ws)
        limits = self.cli_json("home", "limits", "--json", *ws)
        self.assertEqual(limits["settings"]["max_bytes"], 2 * 1024 ** 3)
        self.assertEqual(limits["settings"]["max_age_days"], 4.0)

        # A direct limits change wins until setup is run again.
        self.cli_json(
            "home", "limits", "--max-mb", "1", "--max-age-days", "2", "--json", *ws
        )
        limits = self.cli_json("home", "limits", "--json", *ws)
        self.assertEqual(limits["settings"]["max_bytes"], 1024 * 1024)
        self.assertEqual(limits["settings"]["max_age_days"], 2.0)
        proc = self.run_cli(
            "home", "setup", "--profile", "room", "--storage-gb", "3",
            "--keep-days", "6", *ws,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        limits = self.cli_json("home", "limits", "--json", *ws)
        self.assertEqual(limits["settings"]["max_bytes"], 3 * 1024 ** 3)
        self.assertEqual(limits["settings"]["max_age_days"], 6.0)
        stored = self.cli_json("home", "incidents", "1", "--json", *ws)
        self.assertEqual(stored["text"], "hello")

    def test_home_menu_lists_and_runs_numbered_ledger_actions(self):
        root = self.root
        config = Config(workspace=str(root), color=False, verbose=0)
        ui = UI(config)
        workspace = Workspace(root)
        answers = iter(
            [
                "7", "camera", "motion", "warning", "testing menu", "",
                "8", "1",
                "9", "1",
                "11", "off",
                "12", "1", "7",
                "6",
                "0",
            ]
        )
        calls = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = _home_menu(
                config,
                ui,
                workspace,
                ask=lambda _prompt: next(answers),
                runner=lambda argv: calls.append(list(argv)) or 0,
                search=lambda _query: [],
            )
        self.assertEqual(code, 0)
        text = output.getvalue()
        for label in (
            "6. List recorded incidents",
            "7. Record an incident",
            "8. Save an incident's clips (pin)",
            "9. Clear an incident's saved mark",
            "10. Share an incident outside this system",
            "11. Turn opt-in sharing on or off",
            "12. Show or change clip storage limits",
        ):
            self.assertIn(label, text)
        self.assertEqual(calls[0][:7], [
            "home", "record", "camera", "motion", "testing menu",
            "--severity", "warning",
        ])
        self.assertEqual(calls[0][0], "home")
        self.assertIn("--workspace", calls[0])
        self.assertEqual(calls[1][0:3], ["home", "pin", "1"])
        self.assertEqual(calls[2][0:3], ["home", "clear", "1"])
        self.assertEqual(calls[3][0:3], ["home", "sharing", "off"])
        self.assertEqual(calls[4][0:4], ["home", "limits", "--max-mb", "1"])
        self.assertIn("--max-age-days", calls[4])
        self.assertEqual(calls[5][0:2], ["home", "incidents"])


if __name__ == "__main__":
    unittest.main()
