"""Tests for the local Security Center module."""

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import netmap
from offgrid.private import ensure_private_dir, windows_acl_owner_only
from offgrid.security_center import (
    SecurityCenter,
    SecurityCenterError,
    redact_secrets,
)

SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"


def _grant_everyone(path: Path) -> None:
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    icacls = Path(system_root) / "System32" / "icacls.exe"
    subprocess.run(
        [str(icacls), str(path), "/grant", "*S-1-1-0:(OI)(CI)F"],
        check=True,
        capture_output=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class SecurityCenterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.center = SecurityCenter(self.root, clock=self.clock)

    def _secret_file(self):
        path = self.root / "leak.py"
        path.write_text(
            'api_key = "%s"\npassword = "supersecretvalue"\n' % SECRET,
            encoding="utf-8",
        )
        return path

    def test_review_finds_secret_and_never_returns_its_value(self):
        self._secret_file()
        report = self.center.review(run_network=False)
        self.assertEqual(report["overall"], "fail")
        audit_check = next(
            item for item in report["checks"] if item["id"] == "workspace_audit"
        )
        self.assertEqual(audit_check["status"], "fail")
        self.assertGreaterEqual(len(report["findings"]), 1)
        serialized = json.dumps(report)
        self.assertNotIn(SECRET, serialized)
        self.assertNotIn("supersecretvalue", serialized)
        self.assertNotIn("evidence", report["findings"][0])
        json.dumps(report)  # must be valid JSON-serializable data

    def test_clean_workspace_review_passes_audit_and_is_read_only(self):
        report = self.center.review(run_network=False)
        audit_check = next(
            item for item in report["checks"] if item["id"] == "workspace_audit"
        )
        self.assertEqual(audit_check["status"], "pass")
        self.assertFalse(
            (self.root / ".offgrid" / "command-center" / "security-events.json").exists()
        )
        self.assertFalse((self.root / ".offgrid" / "security-events.json").exists())

    def test_audit_exception_is_reported_as_warning(self):
        with mock.patch(
            "offgrid.security_center.audit.review_workspace",
            side_effect=RuntimeError("scanner broke"),
        ):
            report = self.center.review(run_network=False)
        audit_check = next(
            item for item in report["checks"] if item["id"] == "workspace_audit"
        )
        self.assertEqual(audit_check["status"], "warn")
        self.assertIn("could not finish", audit_check["detail"])
        self.assertEqual(report["overall"], "warn")

    def test_wildcard_listener_is_flagged(self):
        connections = [
            netmap.Connection("tcp", "0.0.0.0:8080", "0.0.0.0:*", "LISTEN"),
            netmap.Connection("tcp", "127.0.0.1:8099", "0.0.0.0:*", "LISTEN"),
        ]
        with mock.patch(
            "offgrid.security_center.netmap.collect", return_value=(connections, "ss")
        ):
            report = self.center.review(run_network=True)
        item = next(
            check for check in report["checks"] if check["id"] == "network_listeners"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn("all interfaces", item["detail"])
        self.assertIn("8080", item["detail"])
        self.assertIn("loopback", item["hint"])

    def test_missing_connection_table_is_skipped(self):
        with mock.patch(
            "offgrid.security_center.netmap.collect", return_value=([], "")
        ):
            report = self.center.review(run_network=True)
        item = next(
            check for check in report["checks"] if check["id"] == "network_listeners"
        )
        self.assertEqual(item["status"], "skip")
        self.assertNotEqual(report["overall"], "fail")

    def test_network_exception_is_skipped(self):
        with mock.patch(
            "offgrid.security_center.netmap.collect",
            side_effect=OSError("no ss here"),
        ):
            report = self.center.review(run_network=True)
        item = next(
            check for check in report["checks"] if check["id"] == "network_listeners"
        )
        self.assertEqual(item["status"], "skip")
        self.assertIn("could not be read", item["detail"])

    def test_runtime_defence_alerts_are_warned(self):
        with mock.patch(
            "offgrid.security_center.immune.summary_for",
            return_value="runtime defence 2 active block(s), 3 alert(s); offgrid security sentinel",
        ):
            report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "runtime_defence"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn("2 active", item["detail"])
        self.assertIn("3 recorded", item["detail"])

    def test_runtime_defence_exception_is_warned(self):
        with mock.patch(
            "offgrid.security_center.immune.summary_for",
            side_effect=OSError("bad state"),
        ):
            report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "runtime_defence"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn("could not be read", item["detail"])

    def test_local_model_check_reports_count_without_reading_models(self):
        models = self.root / "models"
        models.mkdir()
        (models / "tiny.gguf").write_bytes(b"not a real model")
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "local_models"
        )
        self.assertEqual(item["status"], "pass")
        self.assertIn("1 local GGUF", item["detail"])

    @unittest.skipUnless(os.name == "nt", "Windows ACLs")
    def test_windows_private_permissions_report_loose_and_hardened(self):
        state = self.root / ".offgrid"
        command = state / "command-center"
        command.mkdir(parents=True)
        profile = command / "profile.json"
        profile.write_text("{}\n", encoding="utf-8")
        _grant_everyone(state)
        _grant_everyone(command)
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn(".offgrid", item["detail"])
        self.assertNotIn("S-1-", json.dumps(item))
        username = os.environ.get("USERNAME", "")
        if username:
            self.assertNotIn(username.lower(), item["detail"].lower())

        ensure_private_dir(command)
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "pass", item)
        self.assertIn("Windows permissions allow only your account", item["detail"])

    @unittest.skipUnless(os.name == "nt", "Windows ACLs")
    def test_windows_private_permissions_unverified_is_warned(self):
        state = self.root / ".offgrid" / "command-center"
        ensure_private_dir(state)
        with mock.patch(
            "offgrid.security_center.windows_acl_owner_only", return_value=None
        ):
            report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn("could not be verified", item["detail"])

    @unittest.skipUnless(os.name == "nt", "Windows ACLs")
    def test_windows_private_permissions_without_state_passes(self):
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "pass")
        self.assertIn("no private state files are present", item["detail"])

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits")
    def test_private_permissions_report_loose_file_and_fixed_file(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        profile = state / "profile.json"
        profile.write_text("{}\n", encoding="utf-8")
        os.chmod(profile, 0o644)
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "warn")
        self.assertIn("profile.json", item["detail"])

        os.chmod(state, 0o700)
        os.chmod(profile, 0o600)
        report = self.center.review(run_network=False)
        item = next(
            check for check in report["checks"] if check["id"] == "private_permissions"
        )
        self.assertEqual(item["status"], "pass")

    def _add_events(self):
        first = self.center.add_event(
            "auth",
            "Failed sign-in",
            "Bearer abcdefghijklmnop and password=hunter2 from a test",
            "medium",
        )
        self.clock.advance(5)
        second = self.center.add_event("audit", "Routine check", "all clear", "info")
        return first, second

    def test_events_are_private_redacted_and_persistent(self):
        first, second = self._add_events()
        self.assertEqual(first["title"], "Failed sign-in")
        self.assertNotIn("abcdefghijklmnop", first["detail"])
        self.assertNotIn("hunter2", first["detail"])
        self.assertIn("[redacted]", first["detail"])
        self.assertFalse(first["acknowledged"])
        self.clock.advance(5)
        self.assertEqual(self.center.events(), [first, second])
        self.assertEqual(SecurityCenter(self.root, clock=self.clock).events(1), [second])

        if os.name == "posix":
            path = self.root / ".offgrid" / "command-center" / "security-events.json"
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        elif os.name == "nt":
            path = self.root / ".offgrid" / "command-center" / "security-events.json"
            self.assertIs(windows_acl_owner_only(path), True)

    def test_event_validation(self):
        with self.assertRaises(SecurityCenterError):
            self.center.add_event("not-a-kind", "bad kind")
        with self.assertRaises(SecurityCenterError):
            self.center.add_event("note", "bad severity", severity="urgent")
        with self.assertRaises(SecurityCenterError):
            self.center.add_event("note", "   ")
        self.assertEqual(self.center.events(), [])

    def test_acknowledge_one_and_all(self):
        first, second = self._add_events()
        self.assertEqual(self.center.acknowledge(first["id"]), 1)
        self.assertTrue(self.center.events()[0]["acknowledged"])
        self.assertFalse(self.center.events()[1]["acknowledged"])
        self.assertEqual(self.center.acknowledge(), 1)
        self.assertTrue(all(item["acknowledged"] for item in self.center.events()))
        with self.assertRaises(SecurityCenterError):
            self.center.acknowledge("missing-id")

    def test_clear_events_requires_confirm(self):
        self._add_events()
        with self.assertRaises(SecurityCenterError):
            self.center.clear_events()
        self.assertEqual(len(self.center.events()), 2)
        self.assertEqual(self.center.clear_events(confirm=True), 2)
        self.assertEqual(self.center.events(), [])

    def test_event_log_is_bounded_and_corrupt_log_is_tolerated(self):
        for index in range(105):
            self.center.add_event("note", f"event {index}")
        events = self.center.events(200)
        self.assertEqual(len(events), 100)
        self.assertEqual(events[-1]["title"], "event 104")

        path = self.root / ".offgrid" / "command-center" / "security-events.json"
        path.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(self.center.events(), [])
        report = self.center.review(run_network=False)
        self.assertEqual(report["events"]["total"], 0)
        self.assertFalse(report["events"]["available"])
        self.assertTrue(report["events"]["damaged"])
        self.assertEqual(report["overall"], "warn")
        incident = next(
            check for check in report["checks"] if check["id"] == "incident_log"
        )
        self.assertEqual(incident["status"], "warn")

    def test_missing_event_ids_and_duplicates_load_stably(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        path = state / "security-events.json"
        items = [
            {"at": 10, "kind": "note", "severity": "info", "title": "same"},
            {"at": 10, "kind": "note", "severity": "info", "title": "same"},
            {"id": "fixed", "at": 20, "kind": "note", "severity": "info", "title": "one"},
            {"id": "fixed", "at": 21, "kind": "note", "severity": "info", "title": "two"},
        ]
        path.write_text(json.dumps({"version": 1, "events": items}), encoding="utf-8")
        first = SecurityCenter(self.root, clock=self.clock).events()
        second = SecurityCenter(self.root, clock=self.clock).events()
        ids = [item["id"] for item in first]
        self.assertEqual(len(ids), 4)
        self.assertEqual(len(set(ids)), 4)
        self.assertEqual(ids, [item["id"] for item in second])

    def test_damaged_log_is_kept_before_a_new_event(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        path = state / "security-events.json"
        path.write_text("{not valid json", encoding="utf-8")
        self.center.add_event("note", "after damage")
        backups = list(state.glob("security-events.corrupt-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{not valid json")
        self.assertEqual([item["title"] for item in self.center.events()], ["after damage"])

    def test_event_symlink_is_rejected_when_supported(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        target = self.root / "outside.json"
        target.write_text("{}", encoding="utf-8")
        link = state / "security-events.json"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(SecurityCenterError):
            self.center.events()
        with self.assertRaises(SecurityCenterError):
            self.center.add_event("note", "test")
        report = self.center.review(run_network=False)
        self.assertEqual(report["events"]["available"], False)
        self.assertEqual(report["overall"], "warn")

    def test_checklist_derives_actions_from_review(self):
        self._secret_file()
        with mock.patch(
            "offgrid.security_center.netmap.collect",
            return_value=(
                [netmap.Connection("tcp", "0.0.0.0:8080", "0.0.0.0:*", "LISTEN")],
                "ss",
            ),
        ):
            self.center.add_event("incident", "Test event")
            report = self.center.review(run_network=True)
        items = self.center.checklist(report)
        ids = [item["id"] for item in items]
        self.assertEqual(ids[0], "fix_findings")
        self.assertIn("limit_listeners", ids)
        self.assertIn("acknowledge_events", ids)
        self.assertIn("backup_state", ids)
        self.assertTrue(all(item["done"] is False for item in items))
        for item in items:
            json.dumps(item)

    def test_summary_and_human_status_shape(self):
        self._secret_file()
        text = self.center.summary()
        self.assertIn("security fail:", text)
        self.assertNotIn(SECRET, text)
        report = self.center.review(run_network=False)
        self.assertIsInstance(report["generated_at"], float)
        self.assertEqual(
            set(report["counts"]), {"pass", "warn", "fail", "skip"}
        )
        self.assertIn("disclaimer", report)

    def test_redact_secrets_helper(self):
        self.assertEqual(redact_secrets("Bearer abcdefghijklmnop"), "[redacted]")
        self.assertEqual(redact_secrets("password=supersecret"), "[redacted]")
        self.assertEqual(
            redact_secrets("https://user:secret@example.test/"), "https://[redacted]@example.test/"
        )
        self.assertEqual(
            redact_secrets(
                "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"
            ),
            "[redacted private key]",
        )
        self.assertEqual(len(redact_secrets("x" * 1000, 50)), 50)

    def test_symlinked_state_directory_is_rejected(self):
        target = self.root / "real-state"
        target.mkdir()
        link = self.root / ".offgrid"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(SecurityCenterError):
            self.center.add_event("note", "test")


if __name__ == "__main__":
    unittest.main()
