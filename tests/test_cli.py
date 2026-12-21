"""The CLI as a user would run it: `python3 -m offgrid ...` against a fake server."""

import hashlib
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.config import Config
from offgrid.memory import MemoryStore
from offgrid.primary import BACKUP_MANIFEST, continuity_kit
from tests.fake_llm import serve, text, tool, when
from tests.test_images import make_png

REPO_ROOT = Path(__file__).resolve().parent.parent

PLAN = {
    "summary": "create hello.py",
    "steps": [
        {
            "id": 1,
            "title": "create hello.py",
            "agent": "coder",
            "task": "Create hello.py",
            "files": ["hello.py"],
            "depends_on": [],
        }
    ],
    "verify": "",
}


def script() -> list:
    return [
        when("planner", text(json.dumps(PLAN))),
        when("coder", tool("write_file", path="hello.py", content="print('hello')\n")),
        when("coder", tool("finish", summary="created hello.py")),
        when("reviewer", text('{"verdict": "approve", "issues": [], "instructions": ""}')),
        when("lead", text("Created hello.py.")),
    ]


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_cli(self, *args, timeout=90, input_text=None, env_extra=None):
        env = dict(os.environ)
        env.pop("PYTHONIOENCODING", None)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        env.setdefault("OFFGRID_APP_ROOT", str(self.root))
        if env_extra:
            env.update(env_extra)
        run_kwargs = {
            "cwd": str(self.root),
            "env": env,
            "capture_output": True,
            "text": True,
            "errors": "replace",
            "timeout": timeout,
        }
        if input_text is None:
            run_kwargs["stdin"] = subprocess.DEVNULL
        else:
            run_kwargs["input"] = input_text
        return subprocess.run(
            [sys.executable, "-m", "offgrid", *args],
            **run_kwargs,
        )

    def _fake_posix_speech(self):
        if os.name != "posix":
            self.skipTest("the fake local speech helper needs POSIX shell scripts")
        bin_dir = self.root / "fake-voice-bin"
        bin_dir.mkdir()
        log = self.root / "spoken.txt"
        script = "#!/bin/sh\n/bin/cat >> " + shlex.quote(str(log)) + "\n"
        for name in ("espeak-ng", "say"):
            path = bin_dir / name
            path.write_text(script, encoding="utf-8")
            path.chmod(0o755)
        return bin_dir, log

    def _fake_stt_command(self):
        script = self.root / "fake-stt.py"
        counter = self.root / "fake-stt-count"
        script.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "counter = Path(sys.argv[1])\n"
            "count = int(counter.read_text()) if counter.exists() else 0\n"
            "counter.write_text(str(count + 1))\n"
            "print('create hello.py' if count == 0 else '/quit')\n",
            encoding="utf-8",
        )
        command = " ".join(
            shlex.quote(part)
            for part in (sys.executable, str(script), str(counter))
        )
        return command, counter

    def _voice_chat_args(self, model):
        return [
            "chat",
            "--voice-chat",
            "--endpoint",
            model.url,
            "--model",
            "fake",
            "--auto",
            "--effort",
            "fast",
            "--workspace",
            str(self.root),
            "--no-color",
            "--listen-seconds",
            "1",
        ]

    def test_run_json_mode(self):
        model = serve(script())
        self.addCleanup(model.stop)
        proc = self.run_cli(
            "run",
            "create hello.py",
            "--endpoint",
            model.url,
            "--model",
            "fake",
            "--auto",
            "--no-color",
            "--effort",
            "fast",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["changed_files"], ["hello.py"])
        self.assertEqual(payload["review"]["verdict"], "approve")
        self.assertEqual(payload["task"], "create hello.py")
        self.assertTrue((self.root / "hello.py").exists())
        self.assertIn("session", payload)
        # JSON runs never block on a human: lessons come back pending.
        self.assertTrue(payload["lessons"])
        self.assertTrue(payload["pending_lessons"])
        self.assertEqual(payload["pending_lessons"][0]["kind"], "fact")

    def test_run_without_server_fails_cleanly(self):
        proc = self.run_cli(
            "run",
            "do something",
            "--endpoint",
            "http://127.0.0.1:9/v1",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cannot reach", proc.stderr)

    def test_agents_command(self):
        proc = self.run_cli("agents", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for name in ("planner", "coder", "reviewer", "tester", "lead"):
            self.assertIn(name, proc.stdout)

    def test_training_setup_and_diagnose_are_json_workflows(self):
        (self.root / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
        proc = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--keep-reports",
            "5",
            "--test-timeout",
            "30",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        setup = json.loads(proc.stdout)
        self.assertTrue(Path(setup["config_path"]).is_file())
        self.assertEqual(setup["config"]["software_paths"], ["."])
        self.assertEqual(setup["config"]["keep_reports"], 5)
        self.assertEqual(setup["config"]["test_timeout"], 30)

        proc = self.run_cli("training", "status", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("keep_reports=5", proc.stdout)
        self.assertIn("test_timeout=30s", proc.stdout)

        proc = self.run_cli(
            "training",
            "diagnose",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertTrue(report["healthy"])
        self.assertEqual(report["software"]["files"], 1)
        self.assertTrue(any(check["name"] == "python-syntax" for check in report["checks"]))

    def test_training_diagnose_overrides_retention_and_timeout(self):
        (self.root / "app.py").write_text(
            "def ok():\n    return 1\n", encoding="utf-8"
        )
        proc = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--keep-reports",
            "5",
            "--test-timeout",
            "30",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

        first = self.run_cli(
            "training",
            "diagnose",
            "--no-hardware",
            "--no-model-summary",
            "--keep-reports",
            "1",
            "--test-timeout",
            "7",
            "--json",
            "--no-color",
        )
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        report = json.loads(first.stdout)
        self.assertEqual(report["config"]["keep_reports"], 1)
        self.assertEqual(report["config"]["test_timeout"], 7)
        self.assertEqual(report["pruned_reports"], 0)

        second = self.run_cli(
            "training",
            "diagnose",
            "--no-hardware",
            "--no-model-summary",
            "--keep-reports",
            "1",
            "--test-timeout",
            "7",
            "--json",
            "--no-color",
        )
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        report = json.loads(second.stdout)
        self.assertEqual(report["config"]["keep_reports"], 1)
        self.assertEqual(report["pruned_reports"], 1)
        runs = self.root / ".offgrid" / "training" / "runs"
        self.assertEqual(len(list(runs.glob("*.json"))), 1)

    def test_training_diagnose_test_timeout_override_stops_slow_command(self):
        parts = [sys.executable, "-c", "import time; time.sleep(5)"]
        command = (
            subprocess.list2cmdline(parts) if os.name == "nt" else shlex.join(parts)
        )
        proc = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--tests",
            "--test-command",
            command,
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

        proc = self.run_cli(
            "training",
            "diagnose",
            "--no-hardware",
            "--no-model-summary",
            "--test-timeout",
            "1",
            "--auto",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["config"]["test_timeout"], 1)
        tests = report["software"]["tests"]
        self.assertTrue(tests["ran"])
        self.assertEqual(tests["exit_code"], 124)
        self.assertIn("timed out after 1 second", tests["reason"])

    def test_training_run_reports_pruned_report_count(self):
        (self.root / "app.py").write_text(
            "def ok():\n    return 1\n", encoding="utf-8"
        )
        proc = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--keep-reports",
            "1",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

        first = self.run_cli(
            "training", "run", "--json", "--no-color"
        )
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        self.assertEqual(json.loads(first.stdout)["pruned_reports"], 0)

        second = self.run_cli("training", "run", "--no-color")
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        self.assertIn("removed 1 old report(s)", second.stdout)
        self.assertIn("keep_reports=1", second.stdout)

    def test_training_comparison_prints_optional_warnings_separately(self):
        import contextlib
        import io

        from offgrid.cli import _print_training_comparison

        comparison = {
            "available": True,
            "previous_id": "previous-run",
            "failures": {
                "previous": 1,
                "current": 2,
                "delta": 1,
                "new": 1,
                "fixed": 0,
            },
            "warnings": {
                "previous": 2,
                "current": 1,
                "delta": -1,
                "new": 0,
                "fixed": 1,
            },
            "new_failures": [
                {
                    "name": "required-new",
                    "category": "software",
                    "detail": "required detail",
                }
            ],
            "fixed_failures": [],
            "new_warnings": [],
            "fixed_warnings": [
                {
                    "name": "warning-fixed",
                    "category": "hardware",
                    "detail": "warning detail",
                }
            ],
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_training_comparison(comparison)
        text = output.getvalue()

        self.assertIn(
            "failures    1 -> 2 (1 new, 0 fixed) (required)", text
        )
        self.assertIn(
            "warnings    2 -> 1 (0 new, 1 fixed) (optional)", text
        )
        self.assertIn("new failure software · required-new", text)
        self.assertIn("fixed warning hardware · warning-fixed", text)

    def test_training_comparison_reports_duration_state_and_zero_delta(self):
        import contextlib
        import io

        from offgrid.cli import _print_training_comparison

        def render(duration):
            comparison = {
                "available": True,
                "previous_id": "previous-run",
                "failures": {
                    "previous": 0,
                    "current": 0,
                    "delta": 0,
                    "new": 0,
                    "fixed": 0,
                },
                "files": {"previous": 3, "current": 3, "delta": 0},
                "test_duration": duration,
            }
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                _print_training_comparison(comparison)
            return output.getvalue()

        cases = [
            (
                {
                    "previous": None,
                    "current": 1.25,
                    "delta": None,
                    "previous_ran": False,
                    "current_ran": True,
                },
                "duration    1.25s (previous run did not run tests)",
            ),
            (
                {
                    "previous": None,
                    "current": 1.25,
                    "delta": None,
                    "previous_ran": True,
                    "current_ran": True,
                },
                "duration    1.25s (previous run did not report a duration)",
            ),
            (
                {
                    "previous": 2.0,
                    "current": None,
                    "delta": None,
                    "previous_ran": True,
                    "current_ran": True,
                },
                "duration    2.00s previous; current run did not report a duration",
            ),
            (
                {
                    "previous": 2.0,
                    "current": None,
                    "delta": None,
                    "previous_ran": True,
                    "current_ran": False,
                },
                "duration    2.00s previous; no test ran this time",
            ),
        ]
        for duration, expected in cases:
            text = render(duration)
            self.assertIn(expected, text)
            self.assertIn("files       3 -> 3 (no change)", text)

    def test_training_comparison_prints_test_cases_and_local_alerts(self):
        import contextlib
        import io

        from offgrid.cli import _print_training_comparison

        comparison = {
            "available": True,
            "previous_id": "previous-run",
            "failures": {
                "previous": 0,
                "current": 0,
                "delta": 0,
                "new": 0,
                "fixed": 0,
            },
            "warnings": {
                "previous": 0,
                "current": 0,
                "delta": 0,
                "new": 0,
                "fixed": 0,
            },
            "test_failures": {
                "previous": 1,
                "current": 2,
                "delta": 1,
                "new": 1,
                "fixed": 0,
            },
            "new_test_failures": [
                {
                    "path": "tests/test_a.py",
                    "case": "test_two",
                    "kind": "failure",
                    "message": "boom",
                }
            ],
            "fixed_test_failures": [],
            "alerts": [
                {
                    "kind": "new_failure",
                    "severity": "required",
                    "title": "New required failure",
                    "detail": "software · python-syntax: bad",
                },
                {
                    "kind": "duration_regression",
                    "severity": "warning",
                    "title": "Test duration regression",
                    "detail": "1.00s -> 2.00s (+1.00s, +100%)",
                },
            ],
            "test_duration": {
                "previous": 1.0,
                "current": 2.0,
                "delta": 1.0,
                "previous_ran": True,
                "current_ran": True,
            },
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_training_comparison(comparison)
        text = output.getvalue()
        self.assertIn("test cases  1 -> 2 (1 new, 0 fixed)", text)
        self.assertIn("new test    tests/test_a.py::test_two: boom", text)
        self.assertIn(
            "alert       [required] New required failure: software · python-syntax: bad",
            text,
        )
        self.assertIn("duration    1.00s -> 2.00s (+1s)", text)

    def test_training_comparison_prints_healthy_baseline_label(self):
        import contextlib
        import io

        from offgrid.cli import _print_training_comparison

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_training_comparison(
                {
                    "available": True,
                    "previous_id": "healthy-run",
                    "failures": {
                        "previous": 0,
                        "current": 1,
                        "delta": 1,
                        "new": 1,
                        "fixed": 0,
                    },
                },
                "since healthy",
            )
        self.assertIn("since healthy  healthy-run", output.getvalue())

    def test_training_diagnose_prints_since_last_run_comparison(self):
        (self.root / "app.py").write_text(
            "def ok():\n    return 1\n", encoding="utf-8"
        )
        setup = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--no-color",
        )
        self.assertEqual(setup.returncode, 0, setup.stderr + setup.stdout)

        first = self.run_cli("training", "diagnose", "--no-color")
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        self.assertIn("no previous training report", first.stdout)

        (self.root / "broken.py").write_text(
            "def broken(:\n    pass\n", encoding="utf-8"
        )
        second = self.run_cli("training", "diagnose", "--no-color")
        self.assertEqual(second.returncode, 1, second.stderr + second.stdout)
        self.assertIn("since last", second.stdout)
        self.assertIn("failures    0 -> 1 (1 new, 0 fixed)", second.stdout)
        self.assertIn("files       1 -> 2 (+1)", second.stdout)
        self.assertIn("syntax      0 -> 1 (+1)", second.stdout)
        self.assertIn("broken.py:1", second.stdout)

    def test_training_diagnose_offline_blocks_a_saved_test_command(self):
        (self.root / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
        proc = self.run_cli(
            "training",
            "setup",
            "--no-hardware",
            "--no-model-summary",
            "--tests",
            "--test-command",
            "curl https://example.com",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

        proc = self.run_cli(
            "training",
            "diagnose",
            "--offline",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertFalse(report["software"]["tests"]["ran"])
        self.assertIn("offline", report["software"]["tests"]["reason"].lower())

    def test_training_setup_refuses_an_absolute_session_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp)
            (self.root / ".offgrid.json").write_text(
                json.dumps({"session_dir": str(outside)}), encoding="utf-8"
            )
            proc = self.run_cli("training", "setup", "--json", "--no-color")
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("relative", proc.stderr)
            self.assertFalse((outside / "training").exists())

    def test_training_setup_refuses_a_symlinked_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp)
            state = self.root / ".offgrid" / "training"
            state.parent.mkdir(parents=True)
            try:
                state.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            proc = self.run_cli("training", "setup", "--json", "--no-color")
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("symlink", proc.stderr)
            self.assertFalse((outside / "config.json").exists())

    def test_training_status_json_reports_config_warnings(self):
        state = self.root / ".offgrid" / "training"
        state.mkdir(parents=True)
        (state / "config.json").write_text("{not json", encoding="utf-8")
        proc = self.run_cli("training", "status", "--json", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        data = json.loads(proc.stdout)
        self.assertTrue(data["config_warnings"])
        self.assertIn("could not read training config", data["config_warnings"][0])

        proc = self.run_cli("training", "diagnose", "--json", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertTrue(report["config_warnings"])
        self.assertIn(
            "could not read training config", report["config_warnings"][0]
        )

    def test_studio_command_exposes_browser_options(self):
        proc = self.run_cli("studio", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--access-key", proc.stdout)
        self.assertIn("--access-key-file", proc.stdout)
        self.assertIn("--no-open", proc.stdout)
        self.assertIn("--chat-only", proc.stdout)
        self.assertIn("--session-file", proc.stdout)
        self.assertIn("--session-idle-seconds", proc.stdout)
        self.assertIn("--session-ttl-seconds", proc.stdout)

    def test_studio_chat_only_starts_a_chat_hub(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ)
        env.pop("PYTHONIOENCODING", None)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "offgrid",
                "studio",
                "--chat-only",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-open",
                "--workspace",
                str(self.root),
            ],
            cwd=str(self.root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
        try:
            deadline = time.time() + 20
            info = None
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/v1/offgrid/info", timeout=1
                    ) as response:
                        if response.status == 200:
                            info = json.loads(response.read())
                            break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.1)
            if info is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
                self.fail(
                    "chat-only Studio did not answer: "
                    + (proc.stderr.read() if proc.stderr else "")
                )
            self.assertEqual(info["mode"], "chat-only")
            self.assertEqual([agent["key"] for agent in info["agents"]], ["ai"])
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/v1/offgrid/home", timeout=2
                )
            self.assertEqual(caught.exception.code, 503)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_studio_rejects_invalid_session_lifetimes(self):
        proc = self.run_cli("studio", "--session-idle-seconds", "0", "--no-open")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("session idle seconds", proc.stderr)

        proc = self.run_cli(
            "studio",
            "--session-idle-seconds",
            "60",
            "--session-ttl-seconds",
            "30",
            "--no-open",
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("at least the idle", proc.stderr)

    @unittest.skipIf(os.name != "posix", "POSIX permission check")
    def test_studio_access_key_file_refuses_a_public_file(self):
        path = self.root / "studio.key"
        path.write_text("private-key\n", encoding="utf-8")
        os.chmod(path, 0o644)
        proc = self.run_cli(
            "studio",
            "--access-key-file",
            str(path),
            "--host",
            "0.0.0.0",
            "--no-open",
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("not private", proc.stderr)
        self.assertNotIn("private-key", proc.stdout + proc.stderr)

    def test_devices_command_lists_a_registry_and_exposes_safety_flags(self):
        (self.root / ".offgrid").mkdir()
        (self.root / ".offgrid" / "devices.json").write_text(
            json.dumps(
                {
                    "policy": "read-only",
                    "devices": [
                        {
                            "name": "cabin",
                            "adapter": "simulator",
                            "values": {"battery": 80},
                            "points": {
                                "battery": {
                                    "kind": "gauge",
                                    "unit": "%",
                                    "min": 0,
                                    "max": 100,
                                }
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        proc = self.run_cli("devices", "list", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cabin", proc.stdout)
        self.assertIn("battery", proc.stdout)
        self.assertIn("read-only", proc.stdout)
        help_proc = self.run_cli("devices", "--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--device-policy", help_proc.stdout)
        self.assertIn("--allow-dangerous-devices", help_proc.stdout)

    def test_mechanic_recall_stops_when_network_is_denied(self):
        (self.root / ".offgrid.json").write_text(
            json.dumps({"network": "deny"}), encoding="utf-8"
        )
        saved = self.run_cli(
            "mechanic",
            "add",
            "Camp Generator",
            "--kind",
            "generator",
            "--make",
            "Generac",
            "--model-number",
            "GP6500",
            "--json",
            "--no-color",
        )
        self.assertEqual(saved.returncode, 0, saved.stderr + saved.stdout)
        ident = json.loads(saved.stdout)["id"]

        proc = self.run_cli(
            "mechanic",
            "recalls",
            ident,
            "--check",
            "--yes",
            "--json",
            "--no-color",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["online"])
        self.assertFalse(payload["sent"])
        self.assertIn("network access is denied", payload["message"].lower())
        self.assertIn("only the listed fields", proc.stderr.lower())
        self.assertIn("only the local check date is saved", proc.stderr.lower())

    def test_mechanic_command_saves_equipment_and_builds_a_safe_plan(self):
        proc = self.run_cli(
            "mechanic",
            "add",
            "Shop Truck",
            "--kind",
            "vehicle",
            "--make",
            "Ford",
            "--model-number",
            "F-150",
            "--vin",
            "1FTFW1E50MFA00001",
            "--manual",
            "https://www.ford.com/support/owner-manuals",
            "--json",
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        saved = json.loads(proc.stdout)
        self.assertEqual(saved["vin"], "1FTFW1E50MFA00001")
        self.assertTrue(saved["recheck"]["due"])
        self.assertEqual(saved["recheck"]["next"], "")
        self.assertTrue((self.root / ".offgrid" / "mechanic.json").is_file())

        shown = self.run_cli("mechanic", "show", saved["id"], "--json", "--no-color")
        self.assertEqual(shown.returncode, 0, shown.stderr + shown.stdout)
        self.assertTrue(json.loads(shown.stdout)["recheck"]["due"])

        listed = self.run_cli("mechanic", "list", "--json", "--no-color")
        self.assertEqual(listed.returncode, 0, listed.stderr + listed.stdout)
        listed_payload = json.loads(listed.stdout)
        self.assertEqual(listed_payload["count"], 1)
        self.assertEqual(listed_payload["equipment"][0]["last_checked"], "")
        self.assertTrue(listed_payload["equipment"][0]["recheck"]["due"])
        listed_text = self.run_cli("mechanic", "list", "--no-color")
        self.assertEqual(listed_text.returncode, 0, listed_text.stderr + listed_text.stdout)
        self.assertIn("Last checked: never", listed_text.stdout)

        plan = self.run_cli(
            "mechanic",
            "diagnose",
            saved["id"],
            "--symptom",
            "will not start",
            "--json",
            "--no-color",
        )
        self.assertEqual(plan.returncode, 0, plan.stderr + plan.stdout)
        payload = json.loads(plan.stdout)
        self.assertTrue(payload["safety"])
        self.assertTrue(payload["steps"])
        self.assertIn("not the full service manual", json.dumps(payload))
        self.assertEqual(payload["recall_banner"]["status"], "not_checked")

        plan_text = self.run_cli(
            "mechanic", "diagnose", saved["id"], "--symptom", "will not start", "--no-color"
        )
        self.assertEqual(plan_text.returncode, 0, plan_text.stderr + plan_text.stdout)
        self.assertIn("RECALL STATUS", plan_text.stdout)
        self.assertIn("No recall result is stored", plan_text.stdout)

        recall_links = self.run_cli(
            "mechanic",
            "recalls",
            saved["id"],
            "--json",
            "--no-color",
        )
        self.assertEqual(recall_links.returncode, 0, recall_links.stderr + recall_links.stdout)
        recall_payload = json.loads(recall_links.stdout)
        self.assertFalse(recall_payload["online"])
        self.assertFalse(recall_payload["sent"])
        self.assertIn("nhtsa.gov/recalls", json.dumps(recall_payload["links"]))

        blocked = self.run_cli(
            "mechanic",
            "recalls",
            saved["id"],
            "--check",
            "--json",
            "--no-color",
        )
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("--yes", blocked.stderr)

        offline = self.run_cli(
            "mechanic",
            "recalls",
            saved["id"],
            "--check",
            "--yes",
            "--offline",
            "--json",
            "--no-color",
        )
        self.assertEqual(offline.returncode, 0, offline.stderr + offline.stdout)
        offline_payload = json.loads(offline.stdout)
        self.assertFalse(offline_payload["online"])
        self.assertFalse(offline_payload["sent"])
        self.assertIn("offline mode", offline_payload["message"].lower())
        self.assertIn("recall consent", offline.stderr.lower())
        self.assertIn("fields=", offline.stderr.lower())
        self.assertIn("only the listed fields", offline.stderr.lower())

        sources = self.run_cli(
            "mechanic",
            "sources",
            "--kind",
            "vehicle",
            "--make",
            "Chevrolet",
            "--json",
            "--no-color",
        )
        self.assertEqual(sources.returncode, 0, sources.stderr + sources.stdout)
        urls = json.dumps(json.loads(sources.stdout))
        self.assertIn("chevrolet.com", urls)
        self.assertNotIn("ford.com", urls)

        knowledge = self.run_cli(
            "mechanic", "knowledge", "--json", "--no-color"
        )
        self.assertEqual(knowledge.returncode, 0, knowledge.stderr + knowledge.stdout)
        catalog = json.loads(knowledge.stdout)
        self.assertEqual(catalog["count"], len(catalog["sources"]))
        self.assertGreaterEqual(catalog["count"], 20)

        trained = self.run_cli(
            "mechanic", "train", "--json", "--no-color"
        )
        self.assertEqual(trained.returncode, 0, trained.stderr + trained.stdout)
        knowledge = json.loads(trained.stdout)
        self.assertGreaterEqual(knowledge["available"], 30)
        self.assertGreaterEqual(knowledge["pending"], 30)
        self.assertTrue((self.root / ".offgrid" / "memory.db").is_file())

    def test_images_command_exposes_compression_flags(self):
        proc = self.run_cli("images", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--in-place", proc.stdout)
        self.assertIn("--output", proc.stdout)
        self.assertIn("--strip-metadata", proc.stdout)

    def test_images_command_accepts_a_plain_path_and_writes_a_copy(self):
        source = self.root / "pic.png"
        original = make_png()
        source.write_bytes(original)
        proc = self.run_cli(
            "images", "pic.png", "--workspace", str(self.root), "--json", "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["results"][0]["status"], "compressed")
        self.assertTrue((self.root / "pic.compressed.png").is_file())
        self.assertEqual(source.read_bytes(), original)

    def test_research_command_requires_an_explicit_online_opt_in(self):
        help_proc = self.run_cli("research", "--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--online", help_proc.stdout)
        self.assertIn("--save", help_proc.stdout)
        self.assertIn("--source", help_proc.stdout)
        self.assertIn("--research-cache", help_proc.stdout)
        self.assertIn("--refresh-research", help_proc.stdout)
        proc = self.run_cli("research", "solar panel", "--no-color")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("online research is disabled", proc.stderr)

    def test_signals_command_exposes_safety_flags(self):
        proc = self.run_cli("signals", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--signals-port", proc.stdout)
        self.assertIn("--signal-policy", proc.stdout)
        self.assertIn("ir-send", proc.stdout)
        self.assertIn("read-only", proc.stdout)

    def test_agents_command_lists_a_workspace_custom_agent(self):
        roster = self.root / ".offgrid" / "agents.json"
        roster.parent.mkdir(parents=True)
        roster.write_text(
            json.dumps(
                {
                    "agents": [
                        {
                            "key": "security",
                            "title": "who audits the change",
                            "prompt": "You are security.",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        proc = self.run_cli("agents", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("security", proc.stdout)
        self.assertIn("(custom)", proc.stdout)
        self.assertIn("1 custom agent(s)", proc.stdout)

    def test_config_command_is_json(self):
        proc = self.run_cli("config", "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["command_policy"], "ask")

    def test_offline_flag_reaches_config(self):
        proc = self.run_cli("config", "--offline", "--no-color")
        data = json.loads(proc.stdout)
        self.assertTrue(data["offline"])
        self.assertEqual(data["network"], "deny")

    def test_workspace_config_file_is_honoured(self):
        (self.root / ".offgrid.json").write_text(json.dumps({"command_policy": "auto", "parallel": 3}))
        proc = self.run_cli("config", "--no-color")
        data = json.loads(proc.stdout)
        self.assertEqual(data["command_policy"], "auto")
        self.assertEqual(data["parallel"], 3)

    def test_doctor_lists_the_running_server_and_continuity_checks(self):
        model = serve([])
        self.addCleanup(model.stop)
        proc = self.run_cli("doctor", "--endpoint", model.url, "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        balanced = self.run_cli("doctor", "--endpoints", model.url, "--no-color")
        self.assertEqual(balanced.returncode, 0, balanced.stderr)
        self.assertIn("OffGrid", proc.stdout)
        self.assertIn("continuity-kit", proc.stdout)
        self.assertIn("FAIL", proc.stdout)

    def test_doctor_reports_ready_continuity(self):
        model = serve([])
        self.addCleanup(model.stop)
        (self.root / ".offgrid").mkdir()
        (self.root / ".offgrid" / "continuity.md").write_text(
            continuity_kit(Config(), self.root), encoding="utf-8"
        )
        (self.root / "backups").mkdir()
        backup = self.root / "backups" / "copy.txt"
        backup.write_text("backup\n", encoding="utf-8")
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        (self.root / "backups" / BACKUP_MANIFEST).write_text(
            f"{digest}  copy.txt\n", encoding="utf-8"
        )
        (self.root / "models").mkdir()
        (self.root / "models" / "model.gguf").write_bytes(b"GGUF")
        proc = self.run_cli("doctor", "--endpoint", model.url, "--no-color")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("continuity", proc.stdout)
        self.assertIn("ready for a continuity handoff", proc.stdout)

    def test_doctor_reports_project_lexicon_warnings_and_strict_validation(self):
        model = serve([])
        self.addCleanup(model.stop)
        path = self.root / ".offgrid" / "lexicon.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"groups": {"billing": ["ship"]}}), encoding="utf-8"
        )

        proc = self.run_cli("doctor", "--endpoint", model.url, "--no-color")

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("project lexicon: 2 warning(s)", proc.stdout)
        self.assertIn("already belongs to 'deploy'", proc.stdout)
        self.assertIn("recommended: offgrid lexicon --strict", proc.stdout)
        self.assertLess(
            proc.stdout.index("already belongs to 'deploy'"),
            proc.stdout.index("recommended: offgrid lexicon --strict"),
        )

        strict_proc = self.run_cli(
            "doctor", "--strict", "--endpoint", model.url, "--no-color"
        )
        self.assertEqual(strict_proc.returncode, 1, strict_proc.stderr)
        self.assertIn("project lexicon: 2 warning(s)", strict_proc.stdout)
        self.assertIn(
            "strict mode: project lexicon warnings are a failure", strict_proc.stdout
        )

    def test_doctor_strict_passes_without_lexicon_warnings(self):
        model = serve([])
        self.addCleanup(model.stop)
        path = self.root / ".offgrid" / "lexicon.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"groups": {"billing": ["invoice", "receipt"]}}),
            encoding="utf-8",
        )

        proc = self.run_cli(
            "doctor", "--strict", "--endpoint", model.url, "--no-color"
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("project lexicon: no warnings", proc.stdout)

    def test_doctor_json_reports_lexicon_warnings_and_strict_status(self):
        model = serve([])
        self.addCleanup(model.stop)
        path = self.root / ".offgrid" / "lexicon.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"groups": {"billing": ["ship"]}}), encoding="utf-8"
        )

        proc = self.run_cli(
            "doctor",
            "--json",
            "--strict",
            "--endpoint",
            model.url,
            "--no-color",
        )

        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertTrue(proc.stdout.lstrip().startswith("{"))
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["strict"])
        self.assertTrue(payload["strict_failed"])
        self.assertTrue(payload["lexicon"]["strict"])
        self.assertTrue(payload["lexicon"]["strict_failed"])
        self.assertEqual(payload["exit_code"], 1)
        self.assertEqual(payload["lexicon"]["warnings"], payload["lexicon_warnings"])
        self.assertEqual(len(payload["lexicon"]["warnings"]), 2)
        self.assertIn(
            "already belongs to 'deploy'",
            " ".join(payload["lexicon"]["warnings"]),
        )
        self.assertNotIn("api_key", payload["config"])
        self.assertNotIn("fleet_token", payload["config"])

    def test_doctor_json_reports_verified_runtime_identity(self):
        model = serve([])
        self.addCleanup(model.stop)
        from offgrid import runtime_identity

        expected = {}
        for kind in ("python", "llama"):
            runtime = self.root / "runtime" / kind
            runtime.mkdir(parents=True)
            if kind == "python":
                binary = runtime / "bin" / "python3"
                binary.parent.mkdir()
                binary.write_bytes(b"fake python")
                binary.chmod(0o755)
            else:
                binary = runtime / "llama-server"
                binary.write_bytes(b"fake llama")
            payload = runtime_identity.build_fingerprint(
                runtime,
                kind=kind,
                platform="linux-x64",
                version="3.12.16" if kind == "python" else "b9000",
                created="2026-01-01T00:00:00Z",
                installation_id=f"{kind}-local",
            )
            runtime_identity.write_fingerprint(runtime, payload)
            expected[kind] = payload["runtime_id"]

        proc = self.run_cli(
            "doctor", "--json", "--endpoint", model.url, "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(proc.stdout)
        report = payload["runtime_identity"]
        for kind in ("python", "llama"):
            runtime = report["runtimes"][kind]
            self.assertTrue(runtime["recorded"])
            self.assertTrue(runtime["verified"])
            self.assertEqual(runtime["runtime_id"], expected[kind])
        # There is no install-manifest.json in this temporary workspace, so
        # the combined identity is unavailable even though both runtimes are.
        self.assertEqual(report["identity_id"], "")

        human = self.run_cli("doctor", "--endpoint", model.url, "--no-color")
        self.assertEqual(human.returncode, 0, human.stderr + human.stdout)
        self.assertIn("runtime python  3.12.16 verified", human.stdout)
        self.assertIn("runtime llama   b9000 verified", human.stdout)
        self.assertIn("identity    incomplete", human.stdout)

    def test_doctor_json_without_lexicon_warnings_is_clean(self):
        model = serve([])
        self.addCleanup(model.stop)
        path = self.root / ".offgrid" / "lexicon.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps({"groups": {"billing": ["invoice", "receipt"]}}),
            encoding="utf-8",
        )

        proc = self.run_cli(
            "doctor",
            "--json",
            "--strict",
            "--endpoint",
            model.url,
            "--no-color",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["strict"])
        self.assertFalse(payload["strict_failed"])
        self.assertEqual(payload["lexicon"]["warnings"], [])
        self.assertEqual(payload["lexicon_warnings"], [])
        self.assertEqual(payload["exit_code"], 0)

    def test_missing_workspace_is_rejected(self):
        proc = self.run_cli("run", "x", "--workspace", "nope", "--no-color")
        self.assertNotEqual(proc.returncode, 0)

    def test_memory_review_shows_council_verification_evidence(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        store.remember(
            'Council answer to "which flag?", later confirmed by verification: use --jinja',
            kind="lesson",
            source="council: peer",
            status="pending",
            verify_command="python3 -m pytest -q",
            verify_output="1 passed in 0.02s",
        )
        store.close()

        proc = self.run_cli(
            "memory", "review", "--workspace", str(self.root), "--no-color"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("council: peer", proc.stdout)
        self.assertIn("verified with `python3 -m pytest -q`", proc.stdout)
        self.assertIn("1 passed in 0.02s", proc.stdout)

    def test_memory_forgive_removes_ledger_without_reactivating(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        active = store.remember("Keep this accepted fact", kind="fact")
        wrong = store.remember("A wrong lesson", kind="lesson", status="pending")
        store.reject([wrong])
        ledger_id = store.rejected()[0].id
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            str(ledger_id),
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("nothing was restored to active memory", proc.stdout)

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.rejected(), [])
        self.assertEqual([item.id for item in reopened.all()], [active])
        self.assertEqual(reopened.pending(), [])

    def test_memory_forgive_accepts_exact_text(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        active = store.remember("Keep this accepted fact", kind="fact")
        text = "Always run pytest before the tests"
        wrong = store.remember(text, kind="lesson", status="pending")
        store.reject([wrong])
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            text,
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("nothing was restored to active memory", proc.stdout)

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.rejected(), [])
        self.assertEqual([item.id for item in reopened.all()], [active])
        self.assertEqual(reopened.pending(), [])

    def test_memory_forgive_accepts_a_search_query(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        first = store.remember(
            "Always run pytest before the tests", kind="lesson", status="pending"
        )
        second = store.remember(
            "Backups live in the backups directory", kind="lesson", status="pending"
        )
        store.reject([first, second])
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            "test suite before commit",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("nothing was restored to active memory", proc.stdout)

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(
            [item.text for item in reopened.rejected()],
            ["Backups live in the backups directory"],
        )
        self.assertEqual(reopened.pending(), [])

    def test_memory_forgive_shows_search_matches_before_removing_them(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        first_text = "Always run pytest before the tests"
        second_text = "Run pytest before the tests every time"
        other_text = "Backups live in the backups directory"
        first = store.remember(first_text, kind="lesson", status="pending")
        second = store.remember(second_text, kind="lesson", status="pending")
        other = store.remember(other_text, kind="lesson", status="pending")
        store.reject([first, second, other])
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            "pytest before tests",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("matched 2 rejection record(s)", proc.stdout)
        self.assertIn(first_text, proc.stdout)
        self.assertIn(second_text, proc.stdout)
        self.assertNotIn(other_text, proc.stdout)
        self.assertLess(
            proc.stdout.index(first_text),
            proc.stdout.index("forgave 2 rejection record(s)"),
        )
        self.assertLess(
            proc.stdout.index(second_text),
            proc.stdout.index("forgave 2 rejection record(s)"),
        )

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual([item.text for item in reopened.rejected()], [other_text])

    def test_memory_forgive_dry_run_previews_search_matches_without_deleting(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        first_text = "Always run pytest before the tests"
        second_text = "Run pytest before the tests every time"
        other_text = "Backups live in the backups directory"
        first = store.remember(first_text, kind="lesson", status="pending")
        second = store.remember(second_text, kind="lesson", status="pending")
        other = store.remember(other_text, kind="lesson", status="pending")
        store.reject([first, second, other])
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            "pytest before tests",
            "--dry-run",
            "--workspace",
            str(self.root),
            "--no-color",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("matched 2 rejection record(s)", proc.stdout)
        self.assertIn(first_text, proc.stdout)
        self.assertIn(second_text, proc.stdout)
        self.assertNotIn(other_text, proc.stdout)
        self.assertIn(
            "dry run: would forgive 2 rejection record(s); nothing was removed",
            proc.stdout,
        )

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(
            {item.text for item in reopened.rejected()},
            {first_text, second_text, other_text},
        )

    def test_memory_forgive_dry_run_by_id_previews_without_deleting(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        first_text = "First wrong lesson"
        second_text = "Second wrong lesson"
        first = store.remember(first_text, kind="lesson", status="pending")
        second = store.remember(second_text, kind="lesson", status="pending")
        store.reject([first, second])
        ids = [str(item.id) for item in store.rejected()]
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            *ids,
            "--dry-run",
            "--workspace",
            str(self.root),
            "--no-color",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("matched 2 rejection record(s)", proc.stdout)
        self.assertIn(first_text, proc.stdout)
        self.assertIn(second_text, proc.stdout)
        self.assertIn(
            "dry run: would forgive 2 rejection record(s); nothing was removed",
            proc.stdout,
        )

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(
            {item.text for item in reopened.rejected()},
            {first_text, second_text},
        )

    def test_memory_forget_dry_run_previews_active_memories_without_deleting(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        first_text = "Keep this active fact"
        second_text = "Keep this other active fact"
        first = store.remember(first_text, kind="fact")
        second = store.remember(second_text, kind="fact")
        store.close()

        proc = self.run_cli(
            "memory",
            "forget",
            str(first),
            str(second),
            "--dry-run",
            "--workspace",
            str(self.root),
            "--no-color",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("matched 2 active memory record(s)", proc.stdout)
        self.assertIn(first_text, proc.stdout)
        self.assertIn(second_text, proc.stdout)
        self.assertIn(
            "dry run: would forget 2 active memory record(s); nothing was removed",
            proc.stdout,
        )

        reopened = MemoryStore(self.root / ".offgrid" / "memory.db")
        self.addCleanup(reopened.close)
        self.assertEqual(
            {item.text for item in reopened.all()},
            {first_text, second_text},
        )

    def test_memory_forgive_reports_when_nothing_matches(self):
        store = MemoryStore(self.root / ".offgrid" / "memory.db")
        wrong = store.remember(
            "A wrong lesson about deployments", kind="lesson", status="pending"
        )
        store.reject([wrong])
        store.close()

        proc = self.run_cli(
            "memory",
            "forgive",
            "quantum chromodynamics",
            "--workspace",
            str(self.root),
            "--no-color",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no rejection ledger entry matches", proc.stderr + proc.stdout)


    def test_chat_voice_chat_runs_voiced_turn_and_speaks_the_reply(self):
        bin_dir, spoken_log = self._fake_posix_speech()
        stt_command, counter = self._fake_stt_command()
        model = serve(script())
        self.addCleanup(model.stop)

        proc = self.run_cli(
            *self._voice_chat_args(model),
            "--stt-command",
            stt_command,
            env_extra={
                "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            },
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertTrue((self.root / "hello.py").is_file())
        self.assertIn("voice input: custom speech command", proc.stdout)
        self.assertIn("you (voice)> create hello.py", proc.stdout)
        self.assertIn("Created hello.py.", proc.stdout)
        self.assertTrue(spoken_log.is_file())
        self.assertIn("Created hello.py.", spoken_log.read_text(encoding="utf-8"))
        self.assertEqual(counter.read_text(encoding="utf-8").strip(), "2")

    def test_chat_voice_chat_falls_back_to_keyboard_without_a_recognizer(self):
        bin_dir, spoken_log = self._fake_posix_speech()
        model = serve(script())
        self.addCleanup(model.stop)

        proc = self.run_cli(
            *self._voice_chat_args(model),
            input_text="create hello.py\n/quit\n",
            env_extra={"PATH": str(bin_dir)},
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertTrue((self.root / "hello.py").is_file())
        self.assertIn("no offline microphone recognizer found", proc.stdout)
        self.assertIn("using the keyboard", proc.stdout)
        self.assertIn("describe what you want", proc.stdout)
        self.assertIn("Created hello.py.", proc.stdout)
        self.assertTrue(spoken_log.is_file())
        self.assertIn("Created hello.py.", spoken_log.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
