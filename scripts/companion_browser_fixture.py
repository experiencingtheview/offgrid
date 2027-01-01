#!/usr/bin/env python3
"""Temporary loopback hub and sealed relay for the companion browser check.

Starts the real PhoneGateway and RelayServer on throwaway loopback ports with a
throwaway workspace, prints one JSON line with the ports and pairing URL, then
answers JSON commands on stdin until stdin closes or the process is stopped.
It needs no model, internet or third-party package.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import types
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from offgrid.companion_relay import RelayServer  # noqa: E402
from offgrid.phone import PhoneGateway  # noqa: E402


def _config(root: Path) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        workspace=str(root),
        devices_file=".offgrid/devices.json",
        phone_sessions_file=".offgrid/phone-sessions.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        verbose=0,
        color=False,
    )


def _emit(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def main() -> int:
    owned = None
    if len(sys.argv) > 1 and sys.argv[1].strip():
        root = Path(sys.argv[1]).expanduser()
        root.mkdir(parents=True, exist_ok=True)
    else:
        owned = tempfile.TemporaryDirectory(prefix="offgrid-companion-browser-")
        root = Path(owned.name)
    relay = RelayServer(host="127.0.0.1", port=0)
    gateway = PhoneGateway(
        root,
        _config(root),
        port=0,
        bind_host="127.0.0.1",
        address="127.0.0.1",
    )
    try:
        relay.start()
        gateway.start()
        pairing = gateway.pair_companion()
        companion = gateway._companion_backend()
        _emit(
            {
                "ready": True,
                "port": gateway.port,
                "relay_url": relay.url_base,
                "pair_url": pairing["url"],
                "link_url_base": f"{gateway.url_base}/phone/companion/",
            }
        )
        for line in sys.stdin:
            text = line.strip()
            if not text:
                continue
            request_id = None
            try:
                request = json.loads(text)
                if not isinstance(request, dict):
                    raise ValueError("command must be a JSON object")
                request_id = request.get("id")
                command = str(request.get("cmd") or "")
                if command == "link_pairing":
                    result = gateway.pair_companion_link(relay.url_base)
                    _emit(
                        {
                            "id": request_id,
                            "ok": True,
                            "qr_text": result["qr_text"],
                            "url": result["url"],
                        }
                    )
                elif command == "add_alert":
                    alert = companion.add_alert(
                        request.get("level") or "warning",
                        request.get("title") or "Alert",
                        request.get("body") or "",
                        source="browser-check",
                    )
                    _emit({"id": request_id, "ok": True, "alert": alert})
                elif command == "relay_stats":
                    _emit(
                        {
                            "id": request_id,
                            "ok": True,
                            "stats": relay.store.stats(),
                        }
                    )
                elif command == "snapshot":
                    _emit(
                        {
                            "id": request_id,
                            "ok": True,
                            "snapshot": companion.snapshot(online=True),
                        }
                    )
                else:
                    raise ValueError("unknown command: " + command)
            except Exception as exc:  # noqa: BLE001 - report the problem to the check
                _emit({"id": request_id, "ok": False, "error": str(exc)})
    finally:
        try:
            gateway.stop(True)
        finally:
            relay.stop()
            if owned is not None:
                shutil.rmtree(owned.name, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
