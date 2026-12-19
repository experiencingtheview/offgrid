"""Pairing and key revocation tests for Termux hub sign-out-all.

``--sign-out-all`` must stop the hub, revoke paired devices and pending
pairing codes, remove the saved hub access state, clear Studio sessions, and
rotate (or remove, if Python is missing) the access key.  Runtime tests use a
temporary app root and POSIX shell commands.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HUB = REPO_ROOT / "scripts" / "termux_hub.sh"
PAIR = REPO_ROOT / "scripts" / "termux_pair.py"
SH = shutil.which("sh") or "sh"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


class TermuxHubPairingStaticTests(unittest.TestCase):
    def test_sign_out_all_calls_pairing_revocation_and_clears_codes(self):
        text = HUB.read_text(encoding="utf-8")
        start = text.index("revoke_paired_access()")
        end = text.index("# The update helper", start)
        block = text[start:end]
        self.assertIn('python3 "$pair_helper" --root "$ROOT" revoke-all', block)
        self.assertIn('python3 "$pair_helper" --root "$ROOT" clear-codes', block)
        self.assertIn("termux_pair.py", block)
        self.assertIn("hub-access.json", block)
        self.assertIn("remove_hub_access_file", block)
        self.assertIn("revoke_paired_access\n", block)

        signout = block[block.index("sign_out_all()") :]
        self.assertIn("revoke_paired_access", signout)
        # Python is optional for signing out; a missing runtime must not stop
        # the shell before it clears the session, access state, and old key.
        self.assertNotIn(
            "Python is missing; run 'sh scripts/termux_setup.sh' first.",
            signout,
        )
        self.assertIn("removed the old access key", signout)
        self.assertIn('rm -f "$KEY_FILE"', signout)
        self.assertIn("rotate_access_key", signout)

    def test_help_mentions_revoking_paired_devices(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sh, "scripts/termux_hub.sh", "--help"],
                cwd=REPO_ROOT,
                env={**os.environ, "HOME": tmp},
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        help_text = proc.stdout.lower()
        self.assertIn("--sign-out-all", help_text)
        self.assertIn("paired devices", help_text)
        self.assertIn("pairing", help_text)


@unittest.skipUnless(os.name == "posix", "Termux helper runtime uses POSIX shell")
class TermuxHubPairingRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        temp = Path(self._tmp.name)
        self.root = temp / "app root"
        self.scripts = self.root / "scripts"
        self.scripts.mkdir(parents=True)
        shutil.copy2(HUB, self.scripts / "termux_hub.sh")
        self.home = temp / "home"
        self.home.mkdir()
        self.state = self.home / ".offgrid" / "termux-hub"
        self.state.mkdir(parents=True)
        self.key = self.state / "studio-key"
        self.key.write_text("old-access-key\n", encoding="utf-8")
        self.key.chmod(0o600)
        self.sessions = self.state / "studio-sessions.json"
        self.sessions.write_text('{"version": 1, "sessions": {}}\n', encoding="utf-8")
        self.access = self.root / ".offgrid" / "hub-access.json"
        self.pair_log = temp / "pair-calls.log"
        self.port = _free_port()

    def _env(self, **extra):
        env = {
            **os.environ,
            "HOME": str(self.home),
            "OFFGRID_HUB_STATE_DIR": str(self.state),
            "OFFGRID_HUB_PORT": str(self.port),
            "OFFGRID_HUB_LOCAL_ONLY": "1",
            "OFFGRID_HUB_BATTERY_GUARD": "0",
            "OFFGRID_HUB_VOICE_AUTOSTART": "0",
            "OFFGRID_TEST_PAIR_PATH": str(PAIR),
            "OFFGRID_TEST_PAIR_LOG": str(self.pair_log),
        }
        for name in (
            "OFFGRID_HUB_HTTPS",
            "OFFGRID_HUB_KEY_FILE",
            "OFFGRID_HUB_LOG",
            "OFFGRID_MODEL_PID_FILE",
            "OFFGRID_HUB_CHARGE_OFF",
            "OFFGRID_HUB_CHARGE_ON",
        ):
            env.pop(name, None)
        env.update(extra)
        return env

    def _run_sign_out(self, env=None):
        return subprocess.run(
            [SH, str(self.scripts / "termux_hub.sh"), "--sign-out-all", "--yes"],
            cwd=self.root,
            env=env or self._env(),
            capture_output=True,
            text=True,
            timeout=20,
        )

    def _write_pair_wrapper(self, body: str) -> None:
        wrapper = self.scripts / "termux_pair.py"
        wrapper.write_text(
            "import json, os, runpy, sys\n"
            "with open(os.environ['OFFGRID_TEST_PAIR_LOG'], 'a', encoding='utf-8') as handle:\n"
            "    handle.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            + body,
            encoding="utf-8",
        )

    def _real_pair_wrapper(self) -> None:
        self._write_pair_wrapper(
            "runpy.run_path(os.environ['OFFGRID_TEST_PAIR_PATH'], run_name='__main__')\n"
        )

    def _populate_access(self):
        from offgrid.hub_access import HubAccessStore

        store = HubAccessStore(self.root)
        claimed_code = store.create_pairing_code(label_hint="Kitchen tablet")
        claimed = store.claim_pairing_code(
            claimed_code["code"], "Kitchen tablet", caller="192.168.1.20"
        )
        pending = store.create_pairing_code(label_hint="Pending device")
        self.assertTrue(self.access.is_file())
        return store, claimed, pending

    def _pair_calls(self):
        if not self.pair_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.pair_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_sign_out_all_revokes_devices_and_pending_codes(self):
        from offgrid.hub_access import HubAccessError, HubAccessStore

        self._real_pair_wrapper()
        store, claimed, pending = self._populate_access()
        token = claimed["token"]
        device_id = claimed["device"]["id"]
        self.assertTrue(store.validate_device_token(token, touch=False))

        result = self._run_sign_out()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Signed out every device.", result.stdout)
        self.assertIn("New access key file", result.stdout)
        self.assertFalse(self.sessions.exists())
        self.assertNotEqual(self.key.read_text(encoding="utf-8").strip(), "old-access-key")
        self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.access.exists())
        self.assertFalse(self.access.is_symlink())
        calls = self._pair_calls()
        self.assertIn(["--root", str(self.root), "revoke-all"], calls)
        self.assertIn(["--root", str(self.root), "clear-codes"], calls)

        fresh = HubAccessStore(self.root)
        self.assertEqual(fresh.list_devices(), [])
        self.assertIsNone(fresh.validate_device_token(token, touch=False))
        with self.assertRaises(HubAccessError):
            fresh.claim_pairing_code(pending["code"], "Pending device", caller="192.168.1.21")
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_sign_out_all_removes_access_when_pair_helper_fails(self):
        self._write_pair_wrapper("sys.exit(7)\n")
        self._populate_access()

        result = self._run_sign_out()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not revoke paired devices", result.stdout)
        self.assertIn("Signed out every device.", result.stdout)
        self.assertFalse(self.sessions.exists())
        self.assertFalse(self.access.exists())
        self.assertNotEqual(self.key.read_text(encoding="utf-8").strip(), "old-access-key")
        self.assertIn(["--root", str(self.root), "revoke-all"], self._pair_calls())

    def test_sign_out_all_removes_access_when_clear_codes_fails(self):
        self._write_pair_wrapper(
            "if 'revoke-all' in sys.argv:\n"
            "    sys.exit(0)\n"
            "sys.exit(5)\n"
        )
        self._populate_access()

        result = self._run_sign_out()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not revoke paired devices", result.stdout)
        self.assertFalse(self.access.exists())
        calls = self._pair_calls()
        self.assertIn(["--root", str(self.root), "revoke-all"], calls)
        self.assertIn(["--root", str(self.root), "clear-codes"], calls)

    def test_sign_out_all_removes_symlinked_access_link_without_following(self):
        outside = self.root.parent / "outside-access.json"
        outside.write_text('{"keep": true}\n', encoding="utf-8")
        self.access.parent.mkdir(parents=True, exist_ok=True)
        self.access.symlink_to(outside)

        result = self._run_sign_out()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.access.exists())
        self.assertFalse(self.access.is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), '{"keep": true}\n')
        self.assertIn("Signed out every device.", result.stdout)

    def test_sign_out_all_works_without_python_and_deletes_old_key(self):
        self._populate_access()
        # Put a completed charge-switch config in state so stop_all exercises
        # the missing-Python battery/charge restore path too.
        (self.state / "charge-config.json").write_text(
            json.dumps({"stop": 80, "resume": 75, "enabled": True}),
            encoding="utf-8",
        )
        bin_dir = Path(self._tmp.name) / "limited-bin"
        bin_dir.mkdir()
        for name in ("cat", "dirname", "date", "rm", "mkdir", "chmod", "stat"):
            source = shutil.which(name)
            self.assertIsNotNone(source, name)
            (bin_dir / name).symlink_to(source)
        env = self._env(PATH=str(bin_dir))
        self.assertNotIn("python3", env["PATH"])

        result = self._run_sign_out(env=env)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("New access key file", result.stdout)
        self.assertIn("removed the old access key", result.stdout)
        self.assertIn("Signed out every device.", result.stdout)
        self.assertFalse(self.sessions.exists())
        self.assertFalse(self.key.exists())
        self.assertFalse(self.access.exists())
        self.assertEqual(self.key.parent.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
