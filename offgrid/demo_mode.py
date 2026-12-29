"""One-click demo mode: fake RV and fake sensors, isolated and labelled DEMO.

The demo runs the RV Hub with the built-in sensor simulator in a separate data
folder (``<workspace>/.offgrid/demo/rv-hub``). It never points at the real
``rv-hub/data`` folder, never loads a hardware adapter, and labels everything
DEMO and SIMULATED. Stopping the demo deletes nothing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from .providers import is_loopback, local_http_opener

DEMO_LABEL = "DEMO"
DEMO_TOKEN = "DEMO"
DEFAULT_PORT = 8799
SAFETY_LINE = (
    "This is a demo with fake data. Do not use it for real safety decisions. "
    "For a real emergency, call local emergency services."
)
TOUR_STEPS = [
    "Look at the top banner: it says DEMO and SIMULATED. Nothing on this page is real.",
    "Open Power: the battery, solar, and load numbers come from the built-in sensor simulator.",
    "Open Water and Climate: fresh, grey, and black tanks, outside temperature, and room temperatures are fake demos.",
    "Look at Active alerts: they are labelled SIMULATED and are not real safety alerts.",
    "Change the power mode or toggle a light to see the interlock rules in action without hardware.",
    "Try a scenario from the API (typical day, low battery, tanks full, night motion, cold night) to teach one lesson at a time.",
    "Stop the demo with Ctrl+C. Your real RV Hub data folder was not touched.",
]


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def server_script() -> Path:
    return repo_root() / "rv-hub" / "server.mjs"


def demo_data_dir(workspace: Any) -> Path:
    """Isolated demo data folder. Never the real rv-hub/data folder."""
    return Path(workspace).expanduser() / ".offgrid" / "demo" / "rv-hub"


def demo_environment(
    workspace: Any,
    *,
    port: int = DEFAULT_PORT,
    base_env: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    # Remove real hardware and real-hub auth/proxy settings so the demo stays
    # simulated and can always reach its own loopback health check.
    for key in (
        "RV_HUB_ADAPTER_URL",
        "RV_HUB_ADAPTER_MODULE",
        "RV_HUB_ADAPTER_TOKEN",
        "RV_HUB_TOKEN",
        "RV_HUB_PIN",
        "RV_HUB_PUBLIC_ORIGIN",
        "RV_HUB_TRUST_PROXY",
    ):
        env.pop(key, None)
    env["RV_HUB_DEMO"] = "1"
    env["RV_HUB_DATA"] = str(demo_data_dir(workspace))
    env["RV_HUB_HOST"] = "127.0.0.1"
    env["RV_HUB_PORT"] = str(int(port))
    return env


def demo_instructions(workspace: Any, port: int = DEFAULT_PORT) -> Dict[str, Any]:
    safe_port = int(port)
    if safe_port < 1 or safe_port > 65535:
        safe_port = DEFAULT_PORT
    url = f"http://127.0.0.1:{safe_port}/"
    data_dir = demo_data_dir(workspace)
    return {
        "label": DEMO_LABEL,
        "demo": True,
        "simulated": True,
        "isolated": True,
        "url": url,
        "port": safe_port,
        "data_dir": str(data_dir),
        "server_script": str(server_script()),
        "real_data_dir": str(repo_root() / "rv-hub" / "data"),
        "tour": list(TOUR_STEPS),
        "safety": SAFETY_LINE,
        "plain": [
            "OffGrid DEMO MODE",
            "  Fake RV. Fake sensors. Clearly labelled DEMO and SIMULATED.",
            f"  Demo data folder (isolated): {data_dir}",
            f"  Real RV Hub data folder (not touched): {repo_root() / 'rv-hub' / 'data'}",
            f"  Open: {url}",
            "",
            "Guided tour:",
        ]
        + [f"  {index}. {step}" for index, step in enumerate(TOUR_STEPS, 1)]
        + ["", f"Safety: {SAFETY_LINE}"],
    }


def _node_version(node: str) -> Optional[tuple]:
    """Return the Node major/minor version, or None when it cannot be read."""
    try:
        result = subprocess.run(
            [node, "--version"], capture_output=True, text=True, encoding="utf-8", timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = str(result.stdout or "").strip()
    if not text.startswith("v") or result.returncode != 0:
        return None
    parts = text[1:].split(".")
    try:
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return None


def _wait_for_demo(url: str, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    opener = local_http_opener()
    while time.time() < deadline:
        try:
            with opener.open(url + "api/health", timeout=1.0) as response:
                data = json.loads(response.read(32768).decode("utf-8"))
            if isinstance(data, dict) and data.get("demo") is True:
                return True
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            pass
        time.sleep(0.25)
    return False


def run_demo_mode(
    workspace: Any,
    *,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    wait_seconds: float = 20.0,
    node_binary: Optional[str] = None,
    out: Any = print,
) -> int:
    """Start the isolated RV Hub demo. Returns 0 after a clean stop."""
    info = demo_instructions(workspace, port=port)
    script = Path(info["server_script"])
    if not script.is_file():
        out("  The RV Hub demo files were not found next to OffGrid.")
        out("  Use --tour to read the guided tour, or run from a full OffGrid checkout.")
        return 1
    node = node_binary or shutil.which("node")
    if not node:
        out("  Node.js 20.10 or newer is needed for the RV Hub demo and was not found.")
        out("  Install Node from your OS package manager or nodejs.org, then run again.")
        out("  Nothing was changed. Use --tour to read the guided tour now.")
        return 1
    version = _node_version(node)
    if version is None or version < (20, 10):
        out("  Node.js 20.10 or newer is needed for the RV Hub demo.")
        out("  Install or upgrade Node from your OS package manager or nodejs.org, then run again.")
        out("  Nothing was changed. Use --tour to read the guided tour now.")
        return 1
    data_dir = Path(info["data_dir"])
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        out(f"  Could not create the isolated demo folder: {exc}")
        return 1
    for line in info["plain"]:
        out(line)
    out("  Starting the local demo. Press Ctrl+C to stop. No files are deleted.")
    env = demo_environment(workspace, port=info["port"])
    commands = [node, str(script)]
    process = None
    try:
        process = subprocess.Popen(
            commands,
            cwd=str(script.parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        ready = _wait_for_demo(info["url"], timeout=wait_seconds)
        if not ready:
            out("  The demo server did not answer in time. Check that port "
                f"{info['port']} is free and Node is 20.10 or newer.")
            if process.poll() is None:
                process.terminate()
            try:
                output, _ = process.communicate(timeout=5)
            except Exception:
                output = ""
            if output:
                for line in str(output).strip().splitlines()[-5:]:
                    out("    " + line)
            return 1
        out(f"  Demo is ready: {info['url']}")
        if open_browser:
            try:
                webbrowser.open(info["url"])
            except Exception:
                pass
        try:
            process.wait()
        except KeyboardInterrupt:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            out("  Demo stopped. Your real RV Hub data was not touched.")
            return 0
        return 0 if process.returncode in (0, None) else 1
    except KeyboardInterrupt:
        if process is not None and process.poll() is None:
            process.terminate()
        out("  Demo stopped. Your real RV Hub data was not touched.")
        return 0
    except OSError as exc:
        out(f"  Could not start the demo with Node: {exc}")
        return 1


def format_tour(workspace: Any, port: int = DEFAULT_PORT) -> List[str]:
    return list(demo_instructions(workspace, port=port)["plain"])
