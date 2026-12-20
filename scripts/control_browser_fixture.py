#!/usr/bin/env python3
"""Temporary loopback Command Center server for the browser check.

Starts the real Command Center app on a throwaway workspace, prints one JSON
line with the chosen port and root, then serves until stdin closes or the
process is stopped.  It needs no model, network, or third-party package.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.control_center import ControlCenterApp, make_server  # noqa: E402
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError  # noqa: E402


class BrowserFixtureRuntime:
    """Read-only embedded runtime facade so chat stays local and offline."""

    def __init__(self, root: Path, profiles: object, config: object) -> None:
        self._real = EmbeddedRuntime(root, profile=profiles, config=config)

    def status(self) -> dict:
        return self._real.status()

    def ensure_running(self) -> dict:
        return self.status()

    def start(self, wait_seconds: float = 1.0) -> dict:
        return self.status()

    def stop(self) -> dict:
        return self.status()

    def provision(self, *args: object, **kwargs: object) -> dict:
        raise EmbeddedRuntimeError("The browser fixture does not download model files.")

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)


class BrowserFixtureProvider:
    """Deterministic fake model used by the browser check."""

    last_result = {
        "source": "browser-fixture",
        "mode": "embedded",
        "fallback": False,
        "peer_enabled": False,
    }

    def chat(self, messages: object, max_tokens: int = 1024, cancel_event: object = None, **kwargs: object) -> dict:
        last = ""
        system = ""
        for item in list(messages or []):
            if getattr(item, "role", "") == "system":
                system += " " + str(getattr(item, "content", ""))
        for item in reversed(list(messages or [])):
            if getattr(item, "role", "") == "user":
                last = str(getattr(item, "content", ""))
                break
        if "local security fix helper" in system.lower():
            reply = (
                '{"summary": "Browser fixture reviewed the local security issues.", '
                '"actions": [], "manual_steps": ["Review the remaining local warnings."]}'
            )
            stream_callback = kwargs.get("stream_callback")
            if callable(stream_callback):
                stream_callback(reply)
            return {"choices": [{"message": {"content": reply}}]}
        stream_callback = kwargs.get("stream_callback")
        if "cancel this reply" in last.lower():
            for _ in range(200):
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")
                time.sleep(0.025)
        reply = "Browser fixture reply: " + last[:160]
        if callable(stream_callback):
            words = reply.split(" ")
            chunk = []
            for word in words:
                chunk.append(word)
                if len(chunk) >= 2:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("chat request was cancelled")
                    stream_callback(" ".join(chunk) + " ")
                    chunk = []
                    time.sleep(0.03)
            if chunk:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("chat request was cancelled")
                stream_callback(" ".join(chunk))
        return {
            "content": reply,
            "source": "browser-fixture",
        }


def main() -> int:
    owned: tempfile.TemporaryDirectory[str] | None = None
    if len(sys.argv) > 1 and sys.argv[1].strip():
        root = Path(sys.argv[1]).expanduser()
        root.mkdir(parents=True, exist_ok=True)
    else:
        owned = tempfile.TemporaryDirectory(prefix="offgrid-browser-fixture-")
        root = Path(owned.name)
    app = ControlCenterApp(root, provider_factory=lambda: BrowserFixtureProvider())
    app.runtime = BrowserFixtureRuntime(root, app.profiles, app.config)
    server = make_server(root, host="127.0.0.1", port=0, app=app)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    print(json.dumps({"port": int(server.port), "root": str(root)}), flush=True)
    try:
        # The parent keeps stdin open while it needs the server.  EOF or a
        # terminated parent ends the helper.
        try:
            sys.stdin.read()
        except (OSError, ValueError):
            pass
    finally:
        try:
            server.shutdown()
        finally:
            try:
                server.server_close()
            finally:
                thread.join(timeout=3.0)
                if owned is not None:
                    shutil.rmtree(owned.name, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
