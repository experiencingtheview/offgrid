"""Verified local updates for the Termux hub: staging, preservation, rollback."""

import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from offgrid import _ed25519, install_manifest, release

REPO_ROOT = Path(__file__).resolve().parents[1]
HELPER_PATH = REPO_ROOT / "scripts" / "termux_update.py"
HUB_PATH = REPO_ROOT / "scripts" / "termux_hub.sh"
BATTERY_HELPER = REPO_ROOT / "scripts" / "termux_battery.py"
CHARGE_HELPER = REPO_ROOT / "scripts" / "termux_charge.py"
TEST_SEED = bytes.fromhex(
    "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"
)
TEST_PUBLIC = _ed25519.public_key(TEST_SEED)
TEST_KEY_ID = release.key_id_for_public_key(TEST_PUBLIC)
TEST_KEYS = {TEST_KEY_ID: TEST_PUBLIC.hex()}


def _load_helper():
    spec = importlib.util.spec_from_file_location(
        "termux_update_under_test", HELPER_PATH
    )
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {HELPER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPDATE = _load_helper()


def _fake_studio_source(health_mode: str) -> str:
    return f"""#!/usr/bin/env python3
import sys

sys.path.insert(0, {str(REPO_ROOT)!r})

from http.server import BaseHTTPRequestHandler

from offgrid.http_servers import OffGridHTTPServer

MODE = {health_mode!r}
args = sys.argv[1:]
if "--port" in args:
    port = int(args[args.index("--port") + 1])
else:
    port = 8099


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            if MODE == "ok":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"not healthy")
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


class Server(OffGridHTTPServer):
    allow_reuse_address = True


Server(("127.0.0.1", port), Handler).serve_forever()
"""


def _fake_offgrid_source(health_mode: str) -> str:
    return f"""#!/bin/sh
exec python3 "$(dirname "$0")/fake_studio.py" {health_mode} "$@"
"""


def _updater_wrapper_source() -> str:
    return f"""#!/usr/bin/env python3
import sys
from pathlib import Path

repo = Path({str(REPO_ROOT)!r})
sys.path.insert(0, str(repo / "scripts"))
sys.path.insert(0, str(repo))
import termux_update
from offgrid import release

release.PINNED_PUBLIC_KEYS.clear()
release.PINNED_PUBLIC_KEYS.update({TEST_KEYS!r})
raise SystemExit(termux_update.main())
"""


def _write_app_files(
    root: Path,
    marker: str,
    *,
    health_mode: str = "ok",
    real_hub: bool = False,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    scripts = root / "scripts"
    scripts.mkdir(exist_ok=True)
    (root / "OffGrid.sh").write_text(
        _fake_offgrid_source(health_mode), encoding="utf-8"
    )
    (root / "fake_studio.py").write_text(
        _fake_studio_source(health_mode), encoding="utf-8"
    )
    (root / "OffGrid.command").write_text("#!/bin/sh\n", encoding="utf-8")
    (root / "OffGrid.bat").write_text("@echo off\n", encoding="utf-8")
    (root / "offgrid.pyz").write_bytes(b"small portable app\n")
    (root / "README-FIRST.txt").write_text(marker, encoding="utf-8")
    (root / "offgrid").mkdir(exist_ok=True)
    (root / "offgrid" / "__init__.py").write_text(
        f"__version__ = {marker.strip()!r}\n", encoding="utf-8"
    )
    if real_hub:
        shutil.copy2(HUB_PATH, scripts / "termux_hub.sh")
        shutil.copy2(BATTERY_HELPER, scripts / "termux_battery.py")
        shutil.copy2(CHARGE_HELPER, scripts / "termux_charge.py")
        (scripts / "termux_update.py").write_text(
            _updater_wrapper_source(), encoding="utf-8"
        )
    else:
        (scripts / "termux_hub.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (scripts / "termux_update.py").write_text(
            "#!/usr/bin/env python3\n", encoding="utf-8"
        )


def _build_release(
    base: Path,
    version: str,
    marker: str,
    *,
    health_mode: str = "ok",
    real_hub: bool = False,
    extra_files=None,
) -> Path:
    build = base / f"build-{version}-{marker.strip().replace(' ', '-')}"
    staging = build / f"offgrid-{version}"
    _write_app_files(
        staging,
        marker,
        health_mode=health_mode,
        real_hub=real_hub,
    )
    for relative, content in (extra_files or {}).items():
        target = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    manifest = install_manifest.build_manifest(
        staging,
        artifact_kind="portable",
        platform="any",
        version=version,
        created="2026-01-02T03:04:05Z",
    )
    install_manifest.write_manifest(staging, manifest)
    zip_path = base / f"offgrid-{version}-{marker.strip().replace(' ', '-')}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(build).as_posix())
    release.sign_release(zip_path, TEST_SEED, force=True)
    return zip_path


def _seed_user_data(root: Path) -> dict:
    data = {
        ".offgrid/root-state.json": b'{"keep": true}\n',
        "models/keep.gguf": b"model weights stay here\n",
        "logs/hub-old.log": b"old log line\n",
        "config.json": b'{"theme": "night"}\n',
        "MODEL.txt": b"model-name\n",
        "my-notes.txt": b"personal notes\n",
    }
    for relative, content in data.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return data


class TermuxUpdateHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "offgrid-0.5.0"
        _write_app_files(self.root, "old release\n")
        (self.root / "scripts" / "termux_hub.sh").write_text(
            "#!/bin/sh\n# old build\n", encoding="utf-8"
        )
        self.data = _seed_user_data(self.root)
        self.old_readme = (self.root / "README-FIRST.txt").read_bytes()
        self.old_hub = (self.root / "scripts" / "termux_hub.sh").read_bytes()
        self.old_offgrid = (self.root / "OffGrid.sh").read_bytes()

    def workspace(self, name="update"):
        return self.base / f".offgrid-update-{name}"

    def stage(self, zip_path, workspace=None, keys=None):
        workspace = workspace or self.workspace()
        transaction = UPDATE.stage_release(
            self.root,
            zip_path,
            workspace,
            public_keys=TEST_KEYS if keys is None else keys,
        )
        return transaction, workspace

    def test_stage_rejects_tampered_zip_without_touching_the_app(self):
        zip_path = _build_release(self.base, "0.6.0", "new release\n")
        data = bytearray(zip_path.read_bytes())
        data[-10] ^= 1
        zip_path.write_bytes(bytes(data))

        with self.assertRaisesRegex(UPDATE.UpdateError, "SHA-256|zip|manifest|size"):
            self.stage(zip_path)

        self.assertEqual((self.root / "README-FIRST.txt").read_bytes(), self.old_readme)
        self.assertEqual(
            (self.root / "scripts" / "termux_hub.sh").read_bytes(), self.old_hub
        )
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        self.assertFalse(self.workspace().exists())

    def test_stage_rejects_a_release_signed_by_an_unpinned_key(self):
        zip_path = _build_release(self.base, "0.6.0", "new release\n")

        with self.assertRaisesRegex(UPDATE.UpdateError, "not pinned"):
            self.stage(zip_path, keys={})

        self.assertEqual((self.root / "README-FIRST.txt").read_bytes(), self.old_readme)
        self.assertFalse(self.workspace().exists())

    def test_stage_rejects_a_release_that_carries_models_or_user_state(self):
        for name, extra in (
            (
                "models/evil.gguf",
                {"models/evil.gguf": b"bundled model\n"},
            ),
            (
                "config.json",
                {"config.json": b'{"evil": true}\n'},
            ),
        ):
            with self.subTest(name=name):
                zip_path = _build_release(
                    self.base / name.replace("/", "-"),
                    "0.6.0",
                    "new release\n",
                    extra_files=extra,
                )
                with self.assertRaisesRegex(
                    UPDATE.UpdateError, "protected path|private user state"
                ):
                    self.stage(zip_path, self.workspace(name.replace("/", "-")))
                self.assertEqual(
                    (self.root / "README-FIRST.txt").read_bytes(), self.old_readme
                )

    def test_success_keeps_state_models_and_extra_files_and_commits(self):
        zip_path = _build_release(self.base, "0.6.0", "new release\n")
        transaction, workspace = self.stage(zip_path)
        self.assertEqual(transaction["status"], "staged")
        self.assertEqual(self.old_readme, (self.root / "README-FIRST.txt").read_bytes())

        activated = UPDATE.activate_release(self.root, workspace)
        self.assertEqual(activated["status"], "activated")
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "new release\n")
        self.assertNotEqual(
            (self.root / "scripts" / "termux_hub.sh").read_bytes(), self.old_hub
        )
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)

        UPDATE.commit_release(self.root, workspace)
        self.assertFalse(workspace.exists())
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "new release\n")
        self.assertEqual(
            (self.root / "models" / "keep.gguf").read_bytes(),
            b"model weights stay here\n",
        )

    def test_rollback_restores_previous_app_and_preserved_files(self):
        zip_path = _build_release(self.base, "0.6.0", "new release\n")
        _transaction, workspace = self.stage(zip_path)
        UPDATE.activate_release(self.root, workspace)
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "new release\n")

        rolled = UPDATE.rollback_release(self.root, workspace)
        self.assertEqual(rolled["status"], "rolled_back")
        self.assertEqual((self.root / "README-FIRST.txt").read_bytes(), self.old_readme)
        self.assertEqual(
            (self.root / "scripts" / "termux_hub.sh").read_bytes(), self.old_hub
        )
        self.assertEqual((self.root / "OffGrid.sh").read_bytes(), self.old_offgrid)
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        self.assertEqual(UPDATE.rollback_release(self.root, workspace)["status"], "rolled_back")

    def test_activation_verification_failure_restores_previous_files(self):
        zip_path = _build_release(self.base, "0.6.0", "new release\n")
        _transaction, workspace = self.stage(zip_path)
        real_verify = install_manifest.verify_manifest

        def verify(path, manifest=None, **kwargs):
            if Path(path) == self.root.resolve():
                return type(
                    "Report",
                    (),
                    {"ok": False, "errors": ("simulated failure",)},
                )()
            return real_verify(path, manifest, **kwargs)

        with patch.object(UPDATE.install_manifest, "verify_manifest", side_effect=verify):
            with self.assertRaisesRegex(UPDATE.UpdateError, "did not verify"):
                UPDATE.activate_release(self.root, workspace)

        self.assertEqual((self.root / "README-FIRST.txt").read_bytes(), self.old_readme)
        self.assertEqual((self.root / "OffGrid.sh").read_bytes(), self.old_offgrid)
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        transaction = json.loads((workspace / "transaction.json").read_text())
        self.assertEqual(transaction["status"], "rolled_back")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/health", timeout=1
        ) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _wait_for_health(port: int, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _health_ok(port):
            return True
        time.sleep(0.2)
    return False


@unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
class TermuxHubUpdateIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.state = self.home / ".offgrid" / "termux-hub"
        self.port = _free_port()
        self.env = os.environ.copy()
        self.env.update(
            {
                "HOME": str(self.home),
                "TERMUX_VERSION": "1",
                "OFFGRID_HUB_PORT": str(self.port),
                "OFFGRID_HUB_LOCAL_ONLY": "1",
                "OFFGRID_HUB_BATTERY_GUARD": "0",
                "OFFGRID_HUB_UPDATE_TIMEOUT": "3",
            }
        )
        self.root = self.base / "offgrid-0.5.0"
        self._hub_processes = []
        self.addCleanup(self._cleanup_hub)

    def _start_old_hub(self, extra_env=None):
        stdout = self.base / "old-hub.out"
        handle = stdout.open("w", encoding="utf-8")
        env = self.env.copy()
        env.update(extra_env or {})
        process = subprocess.Popen(
            ["sh", str(self.root / "scripts" / "termux_hub.sh")],
            cwd=self.root,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self._hub_processes.append((process, handle))
        if not _wait_for_health(self.port):
            process.poll()
            raise AssertionError(
                "old hub did not start:\n" + stdout.read_text(encoding="utf-8")
            )
        return process

    def _cleanup_hub(self):
        hub = self.root / "scripts" / "termux_hub.sh"
        if hub.is_file():
            subprocess.run(
                ["sh", str(hub), "--stop"],
                cwd=self.root,
                env=self.env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        for process, handle in self._hub_processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            handle.close()
        # A detached hub from the update should already be stopped. Make sure
        # no fake Studio server keeps the test port open.
        deadline = time.monotonic() + 5
        while _health_ok(self.port) and time.monotonic() < deadline:
            time.sleep(0.2)

    def _seed_root(self, health_mode="ok"):
        _write_app_files(
            self.root,
            "old release\n",
            health_mode=health_mode,
            real_hub=True,
        )
        self.data = _seed_user_data(self.root)
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "private-note.txt").write_text("do not lose\n", encoding="utf-8")

    def _run_update(self, zip_path):
        return subprocess.run(
            [
                "sh",
                str(self.root / "scripts" / "termux_hub.sh"),
                "--update",
                str(zip_path),
            ],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_rejects_a_bad_zip_before_stopping_the_hub(self):
        self._seed_root()
        self._start_old_hub()
        key = (self.state / "studio-key").read_text(encoding="utf-8")
        zip_path = _build_release(
            self.base, "0.6.0", "new release\n", real_hub=True
        )
        data = bytearray(zip_path.read_bytes())
        data[-10] ^= 1
        zip_path.write_bytes(bytes(data))

        result = self._run_update(zip_path)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("hub was not stopped and nothing changed", result.stdout)
        self.assertTrue(_health_ok(self.port))
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "old release\n")
        self.assertEqual((self.state / "studio-key").read_text(encoding="utf-8"), key)
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        leftovers = list(self.base.glob(".offgrid-update.*"))
        self.assertEqual(leftovers, [])

    def test_rejects_bad_startup_settings_before_stopping_the_hub(self):
        self._seed_root()
        self._start_old_hub()
        zip_path = _build_release(
            self.base, "0.6.0", "new release\n", real_hub=True
        )
        env = self.env.copy()
        env["OFFGRID_HUB_SESSION_IDLE_SECONDS"] = "not-a-number"

        result = subprocess.run(
            [
                "sh",
                str(self.root / "scripts" / "termux_hub.sh"),
                "--update",
                str(zip_path),
            ],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OFFGRID_HUB_SESSION_IDLE_SECONDS", result.stderr)
        self.assertTrue(_health_ok(self.port))
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "old release\n")
        self.assertEqual(list(self.base.glob(".offgrid-update.*")), [])

    def test_updates_signed_release_keeps_files_and_restarts_hub(self):
        self._seed_root()
        old_process = self._start_old_hub({"OFFGRID_HUB_CHAT_ONLY": "0"})
        key = (self.state / "studio-key").read_text(encoding="utf-8")
        self.assertEqual(
            (self.state / "hub-mode").read_text(encoding="utf-8").strip(),
            "full-team",
        )
        zip_path = _build_release(
            self.base, "0.6.0", "new release\n", real_hub=True
        )

        result = self._run_update(zip_path)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OffGrid updated and running.", result.stdout)
        old_process.wait(timeout=10)
        self.assertTrue(_wait_for_health(self.port))
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "new release\n")
        self.assertEqual((self.state / "studio-key").read_text(encoding="utf-8"), key)
        self.assertEqual(
            (self.state / "private-note.txt").read_text(encoding="utf-8"),
            "do not lose\n",
        )
        self.assertEqual(
            (self.state / "hub-mode").read_text(encoding="utf-8").strip(),
            "full-team",
        )
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        self.assertEqual(list(self.base.glob(".offgrid-update.*")), [])

    def test_restores_previous_release_when_new_hub_is_unhealthy(self):
        self._seed_root(health_mode="ok")
        old_process = self._start_old_hub()
        old_offgrid = (self.root / "OffGrid.sh").read_bytes()
        key = (self.state / "studio-key").read_text(encoding="utf-8")
        zip_path = _build_release(
            self.base,
            "0.7.0",
            "broken release\n",
            health_mode="fail",
            real_hub=True,
        )

        result = self._run_update(zip_path)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rolling back", result.stdout)
        self.assertIn("The previous version was restored.", result.stdout)
        self.assertIn("The previous hub is running again.", result.stdout)
        old_process.wait(timeout=10)
        self.assertTrue(_wait_for_health(self.port))
        self.assertEqual((self.root / "README-FIRST.txt").read_text(), "old release\n")
        self.assertEqual((self.root / "OffGrid.sh").read_bytes(), old_offgrid)
        self.assertEqual((self.state / "studio-key").read_text(encoding="utf-8"), key)
        for relative, content in self.data.items():
            self.assertEqual((self.root / relative).read_bytes(), content)
        self.assertEqual(list(self.base.glob(".offgrid-update.*")), [])


if __name__ == "__main__":
    unittest.main()
