"""Start a real Studio server for the guide browser test."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from offgrid.config import Config
from offgrid.studio import StudioRunner, StudioServer
from offgrid.workspace import Workspace

TRANSCRIPT = """Parts: vent fan, butyl tape
Tools: drill, screwdriver
1. Turn off the battery disconnect.
2. Install the vent fan on the roof.
Warning: use a stable ladder and a spotter.
Connect the generator to the house panel without a transfer switch.
"""


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / "roof-vent-tutorial.txt").write_text(TRANSCRIPT, encoding="utf-8")

    config = Config(
        workspace=str(root),
        color=False,
        verbose=0,
        command_policy="deny",
    )
    runner = StudioRunner(config, Workspace(str(root)))
    server = StudioServer("127.0.0.1", 0, runner)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print("READY " + json.dumps({"url": server.url}), flush=True)
    try:
        sys.stdin.read()
    finally:
        server.stop()
        thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
