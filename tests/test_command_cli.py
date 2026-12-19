"""CLI coverage for `offgrid command`."""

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


if __name__ == "__main__":
    unittest.main()
