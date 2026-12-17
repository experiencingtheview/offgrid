"""Self-debug and housekeeping are safe to run continuously on a server."""

import json
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from offgrid.cli import main
from offgrid.config import Config
from offgrid.maintenance import Maintainer, SelfDebugger
from offgrid.notices import NoticeBoard
from offgrid.self_improve import Request, SelfImprover
from offgrid.ui import UI
from offgrid.workspace import Workspace


class FakeProvider:
    def __init__(self, ok=True, detail="ok, model 'fake'"):
        self.ok = ok
        self.detail = detail

    def health(self):
        return self.ok, self.detail


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            verbose=0,
            color=False,
            command_policy="deny",
        )
        self.improver = SelfImprover(
            Workspace(str(self.root)), self.config, None, UI(self.config)
        )

    def tearDown(self):
        self.tmp.cleanup()

    def add_request(self, request_id, state, created):
        directory = (
            self.root
            / ".offgrid"
            / "self-improve"
            / "requests"
            / request_id
        )
        directory.mkdir(parents=True)
        (directory / "request.json").write_text(
            json.dumps(
                {
                    "id": request_id,
                    "state": state,
                    "created": created,
                    "summary": request_id,
                    "files": [],
                }
            ),
            encoding="utf-8",
        )
        return directory

    def maintainer(self, **overrides):
        values = {
            "provider": FakeProvider(),
            "provider_error": "",
            "retention_days": 30,
            "keep": 20,
        }
        values.update(overrides)
        return Maintainer(
            Workspace(str(self.root)),
            self.config,
            self.improver,
            ui=UI(self.config),
            **values,
        )

    def test_housekeeping_prunes_only_old_terminal_requests(self):
        now = time.time()
        old_rejected = self.add_request("old-rejected", "rejected", now - 4 * 86400)
        old_applied = self.add_request("old-applied", "applied", now - 4 * 86400)
        old_pending = self.add_request("old-pending", "pending", now - 4 * 86400)
        old_failed = self.add_request("old-failed", "rollback_failed", now - 4 * 86400)
        recent_rejected = self.add_request("recent-rejected", "rejected", now - 3600)

        actions = self.maintainer(retention_days=1, keep=0).housekeeping()

        self.assertFalse(old_rejected.exists())
        self.assertTrue(old_applied.exists())
        self.assertTrue(old_pending.exists())
        self.assertTrue(old_failed.exists())
        self.assertTrue(recent_rejected.exists())
        self.assertTrue(any("pruned rejected request old-rejected" in action for action in actions))

    def test_keep_preserves_the_newest_terminal_requests(self):
        now = time.time()
        old = self.add_request("old", "rejected", now - 4 * 86400)
        newer = self.add_request("newer", "rejected", now - 3 * 86400)
        (self.root / ".offgrid" / "self-improve" / "requests" / "applied").mkdir()
        applied = self.root / ".offgrid" / "self-improve" / "requests" / "applied"
        (applied / "request.json").write_text(
            json.dumps(
                {"id": "applied", "state": "applied", "created": now - 4 * 86400}
            ),
            encoding="utf-8",
        )

        self.maintainer(retention_days=1, keep=1).housekeeping()

        self.assertFalse(old.exists())
        self.assertTrue(newer.exists())
        self.assertTrue(applied.exists())

    def test_debugger_reports_a_malformed_request(self):
        broken = self.root / ".offgrid" / "self-improve" / "requests" / "broken"
        broken.mkdir(parents=True)
        (broken / "request.json").write_text("{not json", encoding="utf-8")

        checks = SelfDebugger(
            Workspace(str(self.root)), self.config, self.improver, FakeProvider()
        ).run()
        request_check = next(check for check in checks if check.name == "requests")
        self.assertFalse(request_check.ok)
        self.assertIn("unreadable", request_check.detail)

    def test_run_once_does_not_improve_unless_asked(self):
        report = self.maintainer().run_once(improve=False)

        self.assertTrue(report.healthy, report.as_dict())
        self.assertIsNone(report.improvement)
        self.assertEqual(report.improvement_skipped, "")

    def test_run_once_creates_a_pending_request_when_asked(self):
        request = Request(
            Path("/tmp/unused"),
            {"id": "new", "state": "pending", "summary": "make it better", "files": []},
        )
        maintainer = self.maintainer()
        with patch.object(self.improver, "propose", return_value=request) as propose:
            report = maintainer.run_once(improve=True)

        self.assertIs(report.improvement, request)
        self.assertTrue(report.healthy, report.as_dict())
        propose.assert_called_once()
        self.assertEqual(propose.call_args.kwargs["source"], "maintenance")
        self.assertEqual(propose.call_args.kwargs["quiet"], True)

    def test_run_once_skips_improvement_when_a_request_is_waiting(self):
        self.add_request("waiting", "pending", time.time())

        report = self.maintainer().run_once(improve=True)

        self.assertIsNone(report.improvement)
        self.assertIn("waiting", report.improvement_skipped)

    def test_run_once_does_not_improve_an_unhealthy_server(self):
        maintainer = self.maintainer(provider=FakeProvider(False, "model is down"))
        with patch.object(self.improver, "propose") as propose:
            report = maintainer.run_once(improve=True)

        self.assertIsNone(report.improvement)
        self.assertIn("self-debug checks failed", report.improvement_skipped)
        propose.assert_not_called()

    def test_once_json_cli_reports_a_healthy_server(self):
        self.maintainer().housekeeping()
        output = StringIO()
        with patch("offgrid.cli.open_provider", return_value=FakeProvider()):
            with redirect_stdout(output):
                code = main(
                    [
                        "maintain",
                        "--once",
                        "--json",
                        "--workspace",
                        str(self.root),
                        "--no-color",
                    ]
                )

        self.assertEqual(code, 0, output.getvalue())
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["healthy"])
        self.assertEqual(payload["improvement"], None)
        self.assertTrue(any(check["name"] == "model" for check in payload["checks"]))
        self.assertEqual(payload["notices_created"], [])
        self.assertEqual(payload["notice_error"], "")

    def test_first_healthy_pass_records_no_notice_and_state_is_private(self):
        maintainer = self.maintainer()
        maintainer.housekeeping()  # first-time private dir creation is baseline
        report = maintainer.run_once(improve=False)

        self.assertTrue(report.healthy, report.as_dict())
        self.assertEqual(report.notices_created, [])
        self.assertEqual(report.notice_error, "")
        self.assertFalse((self.root / ".offgrid" / "notices.json").exists())
        state_path = self.root / ".offgrid" / "maintenance-state.json"
        self.assertTrue(state_path.is_file())
        self.assertEqual(stat.S_IMODE(state_path.stat().st_mode) & 0o077, 0)
        data = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertTrue(data["healthy"])
        self.assertEqual(data["failed"], [])

    def test_health_failure_and_recovery_notices_are_not_spammed(self):
        maintainer = self.maintainer(provider=FakeProvider(False, "model is down"))
        maintainer.housekeeping()
        first = maintainer.run_once(improve=False)
        self.assertFalse(first.healthy)
        self.assertEqual(len(first.notices_created), 1)
        notice = first.notices_created[0]
        self.assertEqual(notice["kind"], "health")
        self.assertEqual(notice["title"], "Maintenance needs attention")
        self.assertIn("model: model is down", notice["detail"])
        self.assertEqual(notice["source"], "maintenance")
        board = NoticeBoard(self.root / ".offgrid" / "notices.json")
        self.assertEqual(board.unread_count(), 1)

        # The same failing state on the next pass must not create another notice.
        second = maintainer.run_once(improve=False)
        self.assertFalse(second.healthy)
        self.assertEqual(second.notices_created, [])
        self.assertEqual(board.unread_count(), 1)

        # A different failure set is a meaningful change and gets one notice.
        maintainer.debugger.min_free_gb = 10 ** 12
        changed = maintainer.run_once(improve=False)
        self.assertEqual(len(changed.notices_created), 1)
        self.assertEqual(
            changed.notices_created[0]["title"], "Maintenance failure changed"
        )
        self.assertIn("disk:", changed.notices_created[0]["detail"])
        self.assertEqual(board.unread_count(), 2)
        self.assertEqual(maintainer.run_once(improve=False).notices_created, [])

        # Recovery creates exactly one notice, then healthy passes stay quiet.
        healthy_provider = FakeProvider()
        maintainer.provider = healthy_provider
        maintainer.debugger.provider = healthy_provider
        maintainer.debugger.min_free_gb = 0.0
        recovered = maintainer.run_once(improve=False)
        self.assertTrue(recovered.healthy, recovered.as_dict())
        self.assertEqual(len(recovered.notices_created), 1)
        self.assertEqual(
            recovered.notices_created[0]["title"], "Maintenance is healthy again"
        )
        self.assertEqual(board.unread_count(), 3)
        self.assertEqual(maintainer.run_once(improve=False).notices_created, [])
        self.assertEqual(board.unread_count(), 3)

    def test_new_improvement_records_one_notice(self):
        request = Request(
            Path("/tmp/unused"),
            {"id": "new", "state": "pending", "summary": "make it better", "files": []},
        )
        maintainer = self.maintainer()
        maintainer.housekeeping()
        with patch.object(self.improver, "propose", return_value=request):
            first = maintainer.run_once(improve=True)
            second = maintainer.run_once(improve=True)

        self.assertEqual(len(first.notices_created), 1)
        notice = first.notices_created[0]
        self.assertEqual(notice["kind"], "improvement")
        self.assertEqual(notice["key"], "improvement:new")
        self.assertEqual(notice["title"], "New improvement waits for approval")
        self.assertIn("make it better", notice["detail"])
        self.assertIn("offgrid improve show new", notice["detail"])
        self.assertIn("Nothing was changed automatically", notice["detail"])
        self.assertEqual(second.notices_created, [])
        board = NoticeBoard(self.root / ".offgrid" / "notices.json")
        self.assertEqual(board.unread_count(), 1)
        payload = first.as_dict()
        self.assertEqual(len(payload["notices_created"]), 1)
        self.assertEqual(payload["notice_error"], "")

    def test_housekeeping_changes_record_one_deduped_notice(self):
        maintainer = self.maintainer()
        actions = ["pruned rejected request old-rejected (4.0 days old)"]
        with patch.object(maintainer, "housekeeping", return_value=actions):
            first = maintainer.run_once(improve=False)
            second = maintainer.run_once(improve=False)

        self.assertEqual(len(first.notices_created), 1)
        notice = first.notices_created[0]
        self.assertEqual(notice["kind"], "housekeeping")
        self.assertEqual(notice["title"], "Maintenance changed local state")
        self.assertIn("old-rejected", notice["detail"])
        self.assertEqual(second.notices_created, [])
        board = NoticeBoard(self.root / ".offgrid" / "notices.json")
        self.assertEqual(board.unread_count(), 1)

    def test_notice_board_failure_never_crashes_maintenance(self):
        class BrokenBoard:
            def add(self, **_kwargs):
                raise OSError("disk full")

        maintainer = self.maintainer(notices=BrokenBoard())
        report = maintainer.run_once(improve=False)

        self.assertTrue(report.healthy, report.as_dict())
        self.assertEqual(report.notices_created, [])
        self.assertIn("could not save local notice", report.notice_error)
        self.assertIn("disk full", report.notice_error)
        self.assertIn("notice_error", report.as_dict())

    def test_once_cli_renders_notice_and_home_lists_it(self):
        self.maintainer().housekeeping()
        output = StringIO()
        with patch(
            "offgrid.cli.open_provider",
            return_value=FakeProvider(False, "model is down"),
        ):
            with redirect_stdout(output):
                code = main(
                    [
                        "maintain",
                        "--once",
                        "--workspace",
                        str(self.root),
                        "--no-color",
                    ]
                )
        self.assertEqual(code, 1, output.getvalue())
        rendered = output.getvalue()
        self.assertIn("notice: Maintenance needs attention", rendered)
        self.assertIn("offgrid home notices", rendered)

        home_output = StringIO()
        with redirect_stdout(home_output):
            home_code = main(
                [
                    "home",
                    "notices",
                    "--json",
                    "--workspace",
                    str(self.root),
                    "--no-color",
                ]
            )
        self.assertEqual(home_code, 0, home_output.getvalue())
        payload = json.loads(home_output.getvalue())
        self.assertEqual(payload["unread"], 1)
        self.assertEqual(payload["notices"][0]["kind"], "health")


if __name__ == "__main__":
    unittest.main()
