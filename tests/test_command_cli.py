"""CLI coverage for `offgrid command`."""

import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from offgrid import cli


class _FakeServer:
    instances = []

    def __init__(self, root, host="127.0.0.1", port=0, config=None, **kwargs):
        self.root = Path(root)
        self.host = host
        self.port = port or 8123
        self.config = config
        self.kwargs = kwargs
        self.url = f"http://{host}:{self.port}/"
        self.served = False
        self.stopped = False
        _FakeServer.instances.append(self)

    def serve_forever(self):
        self.served = True

    def stop(self):
        self.stopped = True


class CommandCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _FakeServer.instances = []

    def _args(self, *extra):
        return cli.build_parser().parse_args(
            ["command", "--no-open", "--no-color", "--workspace", str(self.root), *extra]
        )

    def test_parser_defaults_to_loopback(self):
        args = cli.build_parser().parse_args(["command"])
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 8098)
        self.assertFalse(args.no_open)
        self.assertFalse(args.check_loopback)
        self.assertIsNone(args.local_endpoint_url)
        self.assertIsNone(args.local_endpoint_model)
        self.assertFalse(args.json)

    def test_command_registered_and_help_lists_it(self):
        self.assertIn("command", cli.COMMANDS)
        self.assertIn("offgrid command", cli.HELP)

    def test_starts_server_and_stops_cleanly(self):
        out = StringIO()
        err = StringIO()
        with mock.patch("offgrid.control_center.make_server", _FakeServer):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(self._args("--port", "8123"))
        self.assertEqual(code, 0)
        self.assertEqual(len(_FakeServer.instances), 1)
        server = _FakeServer.instances[0]
        self.assertEqual(server.host, "127.0.0.1")
        self.assertEqual(server.port, 8123)
        self.assertEqual(server.root, self.root.resolve())
        self.assertTrue(server.served)
        self.assertTrue(server.stopped)
        self.assertIn("http://127.0.0.1:8123/", out.getvalue())

    def test_rejects_invalid_port_before_server(self):
        err = StringIO()
        with mock.patch("offgrid.control_center.make_server", _FakeServer):
            with redirect_stdout(StringIO()), redirect_stderr(err):
                code = cli.cmd_command(self._args("--port", "99999"))
        self.assertEqual(code, 2)
        self.assertEqual(_FakeServer.instances, [])

    def test_server_refusal_reports_error(self):
        def refuse(*args, **kwargs):
            raise ValueError("host must be a loopback address")

        err = StringIO()
        with mock.patch("offgrid.control_center.make_server", refuse):
            with redirect_stdout(StringIO()), redirect_stderr(err):
                code = cli.cmd_command(self._args("--host", "0.0.0.0"))
        self.assertEqual(code, 1)
        self.assertIn("loopback", err.getvalue().lower())

    def test_keyboard_interrupt_stops_server(self):
        server = _FakeServer(self.root)
        server.serve_forever = mock.Mock(side_effect=KeyboardInterrupt)
        with mock.patch("offgrid.control_center.make_server", return_value=server):
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                code = cli.cmd_command(self._args())
        self.assertEqual(code, 0)
        self.assertTrue(server.stopped)

    def _check_payload(self, **overrides):
        payload = {
            "ok": True,
            "reachable": True,
            "endpoint_safe": "http://127.0.0.1:11434/v1",
            "model": "muse-glimmer-1.5",
            "model_checked": True,
            "model_found": True,
            "models": ["muse-glimmer-1.5:latest", "other-model"],
            "model_count": 2,
            "suggestions": [],
            "message": "The loopback endpoint answered and lists muse-glimmer-1.5.",
            "error": "",
            "checked_at": "2026-12-21T12:00:00Z",
        }
        payload.update(overrides)
        return payload

    def test_check_loopback_prints_result_without_starting_server(self):
        out = StringIO()
        err = StringIO()
        payload = self._check_payload()
        with mock.patch(
            "offgrid.local_endpoint.check_loopback_endpoint", return_value=payload
        ) as checker, mock.patch(
            "offgrid.control_center.make_server", _FakeServer
        ):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(
                    self._args(
                        "--check-loopback",
                        "--local-endpoint-url",
                        "http://127.0.0.1:11434/v1/",
                        "--local-endpoint-model",
                        "muse-glimmer-1.5",
                    )
                )
        self.assertEqual(code, 0)
        self.assertEqual(_FakeServer.instances, [])
        checker.assert_called_once_with(
            "http://127.0.0.1:11434/v1/", "muse-glimmer-1.5", timeout=5.0
        )
        text = out.getvalue()
        self.assertIn("Loopback endpoint: http://127.0.0.1:11434/v1", text)
        self.assertIn("Reachable: yes", text)
        self.assertIn("Model: muse-glimmer-1.5 (listed)", text)
        self.assertIn("Models: muse-glimmer-1.5:latest, other-model", text)
        self.assertIn("Last checked: 2026-12-21T12:00:00Z", text)
        self.assertEqual(err.getvalue(), "")

    def test_check_loopback_uses_saved_settings_and_reports_suggestions(self):
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": "http://127.0.0.1:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.4",
                }
            ),
            encoding="utf-8",
        )
        payload = self._check_payload(
            model="muse-glimmer-1.4",
            model_found=False,
            suggestions=["muse-glimmer-1.5:latest"],
            message="The loopback endpoint answered, but it does not list muse-glimmer-1.4.",
        )
        out = StringIO()
        err = StringIO()
        with mock.patch(
            "offgrid.local_endpoint.check_loopback_endpoint", return_value=payload
        ) as checker:
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(self._args("--check-loopback"))
        self.assertEqual(code, 1)
        checker.assert_called_once_with(
            "http://127.0.0.1:11434/v1", "muse-glimmer-1.4", timeout=5.0
        )
        self.assertIn("Model: muse-glimmer-1.4 (not listed)", out.getvalue())
        self.assertIn("Close matches: muse-glimmer-1.5:latest", out.getvalue())
        self.assertEqual(err.getvalue(), "")

    def test_check_loopback_human_output_strips_terminal_controls(self):
        payload = self._check_payload(
            models=["safe-model", "bad\x1b[31m\nmodel"],
            model_count=2,
            suggestions=["bad\x1b[0m\nnext"],
            error="cannot reach\x1b[2J\nline",
        )
        out = StringIO()
        err = StringIO()
        with mock.patch(
            "offgrid.local_endpoint.check_loopback_endpoint", return_value=payload
        ):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(
                    self._args(
                        "--check-loopback",
                        "--local-endpoint-url",
                        "http://127.0.0.1:11434/v1",
                    )
                )
        self.assertEqual(code, 0)
        human = out.getvalue()
        self.assertNotIn("\x1b", human)
        self.assertIn("Models: safe-model", human)
        self.assertEqual(len(human.splitlines()), 7)

    def test_check_loopback_json_and_validation_errors(self):
        out = StringIO()
        err = StringIO()
        unreachable = self._check_payload(
            reachable=False,
            model_found=False,
            models=[],
            model_count=0,
            message="The loopback endpoint could not be checked.",
            error="cannot reach the loopback endpoint (refused)",
        )
        with mock.patch(
            "offgrid.local_endpoint.check_loopback_endpoint", return_value=unreachable
        ):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(
                    self._args(
                        "--check-loopback",
                        "--local-endpoint-url",
                        "http://127.0.0.1:11434/v1",
                        "--json",
                    )
                )
        self.assertEqual(code, 1)
        self.assertEqual(err.getvalue(), "")
        parsed = json.loads(out.getvalue())
        self.assertFalse(parsed["reachable"])
        self.assertFalse(parsed["ok"])
        self.assertFalse(parsed["model_checked"])
        self.assertIsNone(parsed["model_found"])
        self.assertIn("cannot reach", parsed["error"])
        self.assertEqual(parsed["checked_at"], "2026-12-21T12:00:00Z")

        out = StringIO()
        err = StringIO()
        with mock.patch(
            "offgrid.local_endpoint.check_loopback_endpoint", return_value=unreachable
        ):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.cmd_command(
                    self._args(
                        "--check-loopback",
                        "--local-endpoint-url",
                        "http://127.0.0.1:11434/v1",
                    )
                )
        self.assertEqual(code, 1)
        self.assertEqual(err.getvalue(), "")
        human = out.getvalue()
        self.assertIn("Reachable: no", human)
        self.assertIn(
            "Model: muse-glimmer-1.5 (not checked: endpoint unreachable)", human
        )
        self.assertNotIn("(not listed)", human)
        self.assertIn("Error: cannot reach", human)

        out = StringIO()
        err = StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.cmd_command(self._args("--check-loopback", "--json"))
        self.assertEqual(code, 2)
        parsed = json.loads(out.getvalue())
        self.assertFalse(parsed["ok"])
        self.assertIn("no loopback endpoint URL", parsed["error"])
        for key in (
            "endpoint_safe",
            "model",
            "model_checked",
            "model_found",
            "models",
            "model_count",
            "suggestions",
            "message",
            "checked_at",
        ):
            self.assertIn(key, parsed)
        self.assertEqual(parsed["suggestions"], [])

        out = StringIO()
        err = StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.cmd_command(
                self._args(
                    "--check-loopback",
                    "--local-endpoint-url",
                    "http://192.168.1.50:11434/v1",
                )
            )
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("loopback endpoint host", err.getvalue())
        log_path = self.root / ".offgrid" / "command-center" / "activity-log.json"
        self.assertFalse(log_path.exists())

    def test_check_loopback_flags_require_check_mode(self):
        for extra in (
            ("--json",),
            ("--local-endpoint-url", "http://127.0.0.1:11434/v1"),
            ("--local-endpoint-model", "muse-glimmer-1.5"),
        ):
            with self.subTest(extra=extra):
                out = StringIO()
                err = StringIO()
                with mock.patch("offgrid.cli.prepare") as prepare, mock.patch(
                    "offgrid.control_center.make_server", _FakeServer
                ):
                    with redirect_stdout(out), redirect_stderr(err):
                        code = cli.cmd_command(self._args(*extra))
                self.assertEqual(code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("require --check-loopback", err.getvalue())
                prepare.assert_not_called()
                self.assertEqual(_FakeServer.instances, [])


if __name__ == "__main__":
    unittest.main()
