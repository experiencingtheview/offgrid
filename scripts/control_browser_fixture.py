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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.control_center import ControlCenterApp, make_server  # noqa: E402


def main() -> int:
    owned: tempfile.TemporaryDirectory[str] | None = None
    if len(sys.argv) > 1 and sys.argv[1].strip():
        root = Path(sys.argv[1]).expanduser()
        root.mkdir(parents=True, exist_ok=True)
    else:
        owned = tempfile.TemporaryDirectory(prefix="offgrid-browser-fixture-")
        root = Path(owned.name)
    app = ControlCenterApp(root)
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
