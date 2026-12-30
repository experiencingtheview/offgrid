#!/usr/bin/env python3
"""Measure the OffGrid phone: memory, battery, hub RSS and Studio latency."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_URL = "http://127.0.0.1:8099"
DEFAULT_STATE_DIR = Path.home() / ".offgrid" / "termux-hub"
PID_FILES = (
    ("supervisor", "supervisor.pid"),
    ("studio", "studio.pid"),
    ("model", "llama.pid"),
)
DEFAULT_PROMPT = "Reply with the single word: ready."


def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def parse_meminfo(text: str) -> Dict[str, int]:
    """Return the numeric kB values from /proc/meminfo."""
    values: Dict[str, int] = {}
    for line in text.splitlines():
        name, separator, rest = line.partition(":")
        if not separator:
            continue
        parts = rest.split()
        if not parts or not parts[0].isdigit():
            continue
        values[name.strip()] = int(parts[0])
    return values


def read_meminfo(path: Path = Path("/proc/meminfo")) -> Dict[str, int]:
    try:
        return parse_meminfo(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def memory_report(values: Dict[str, int]) -> Optional[Dict[str, float]]:
    if "MemTotal" not in values:
        return None
    total = values["MemTotal"]
    available = values.get("MemAvailable", values.get("MemFree"))
    report: Dict[str, float] = {
        "total_kib": total,
        "total_mib": round(total / 1024, 1),
    }
    if available is not None:
        report["available_kib"] = available
        report["available_mib"] = round(available / 1024, 1)
    return report


def parse_vm_rss(text: str) -> Optional[int]:
    for line in text.splitlines():
        name, separator, rest = line.partition(":")
        if not separator or name.strip() != "VmRSS":
            continue
        parts = rest.split()
        if parts and parts[0].isdigit():
            return int(parts[0])
    return None


def read_rss(pid: int, proc_root: Path = Path("/proc")) -> Optional[int]:
    try:
        return parse_vm_rss(
            (proc_root / str(pid) / "status").read_text(
                encoding="utf-8", errors="replace"
            )
        )
    except OSError:
        return None


def parse_pid_file(text: str) -> Optional[int]:
    parts = text.split()
    if not parts or not parts[0].isdigit():
        return None
    pid = int(parts[0])
    return pid if pid > 0 else None


def read_pid_file(path: Path) -> Optional[int]:
    try:
        if not path.is_file():
            return None
        return parse_pid_file(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None


def read_state_pids(state_dir: Path) -> Dict[str, int]:
    pids: Dict[str, int] = {}
    for name, filename in PID_FILES:
        pid = read_pid_file(state_dir / filename)
        if pid is not None:
            pids[name] = pid
    return pids


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _normalize_temperature(value: Any) -> Optional[float]:
    number = _number(value)
    if number is None:
        return None
    if number > 200:
        number = number / 10.0
    return round(number, 1)


def _normalize_thermal(value: Any) -> Optional[float]:
    number = _number(value)
    if number is None:
        return None
    if number > 2000:
        number = number / 1000.0
    elif number > 200:
        number = number / 10.0
    return round(number, 1)


def cpu_temperature(root: Optional[Path] = None) -> Optional[float]:
    """Return the hottest readable CPU or SOC thermal-zone temperature."""
    if root is None:
        root = Path("/sys/class/thermal")
    try:
        zones = sorted(root.glob("thermal_zone*"))
    except OSError:
        return None
    values: List[float] = []
    for zone in zones:
        kind = _read_text(zone / "type").lower()
        if not any(label in kind for label in ("cpu", "soc", "ap")):
            continue
        value = _normalize_thermal(_read_text(zone / "temp"))
        if value is not None:
            values.append(value)
    return max(values) if values else None


def normalize_battery(data: Dict[str, Any]) -> Dict[str, Any]:
    report: Dict[str, Any] = {}
    percentage = _number(data.get("percentage"))
    if percentage is not None:
        report["percentage"] = round(percentage, 1)
    status = str(data.get("status") or "").strip()
    if status:
        report["status"] = status
    plugged = str(data.get("plugged") or "").strip()
    if plugged:
        report["plugged"] = plugged
    temperature = _normalize_temperature(data.get("temperature"))
    if temperature is not None:
        report["temperature_c"] = temperature
    health = str(data.get("health") or "").strip()
    if health:
        report["health"] = health
    return report


def battery_from_json(text: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    report = normalize_battery(data)
    return report or None


def _is_battery(directory: Path) -> bool:
    return _read_text(directory / "type").lower() == "battery"


def battery_from_sysfs(root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Read a battery from a power_supply tree, or from its battery child."""
    if root is None:
        configured = os.environ.get("OFFGRID_POWER_SUPPLY_PATH")
        root = Path(configured) if configured else Path("/sys/class/power_supply")
    try:
        if not root.is_dir():
            return None
        candidates = [root] if _is_battery(root) else []
        if not candidates:
            for child in sorted(root.iterdir()):
                if child.is_dir() and _is_battery(child):
                    candidates.append(child)
        if not candidates:
            return None
        source = candidates[0]
    except OSError:
        return None
    data = {
        "percentage": _read_text(source / "capacity"),
        "status": _read_text(source / "status"),
        "health": _read_text(source / "health"),
        "temperature": _read_text(source / "temp"),
    }
    report = normalize_battery(data)
    return report or None


def termux_battery() -> Optional[Dict[str, Any]]:
    command = shutil.which("termux-battery-status")
    if not command:
        return None
    try:
        completed = subprocess.run(
            [command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return battery_from_json(completed.stdout)


def read_key(path: Path) -> str:
    try:
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _reply_text(data: Any) -> str:
    try:
        choices = data["choices"]
        first = choices[0] if isinstance(choices, list) and choices else {}
        message = first.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"].strip()
        if isinstance(first.get("text"), str):
            return first["text"].strip()
        if isinstance(first.get("content"), str):
            return first["content"].strip()
    except (KeyError, TypeError, IndexError):
        pass
    return ""


def probe_chat(
    url: str,
    key: str,
    timeout: float = 30.0,
    opener: Any = urllib.request.urlopen,
) -> Dict[str, Any]:
    """Measure one short, non-streaming Studio chat request."""
    if not key:
        return {"ok": False, "error": "studio key is missing"}
    endpoint = url.rstrip("/") + "/v1/chat/completions"
    body = {
        "model": "offgrid",
        "messages": [{"role": "user", "content": DEFAULT_PROMPT}],
        "max_tokens": 8,
        "n_predict": 8,
        "temperature": 0,
        "stream": False,
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read()
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as error:
        try:
            detail = error.read().decode("utf-8", "replace").strip()
        except Exception:
            detail = ""
        message = "HTTP %s" % error.code
        if detail:
            message += ": " + detail[:300]
        return {"ok": False, "error": message}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"ok": False, "error": str(error)}
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Studio returned invalid JSON"}
    reply = _reply_text(data)
    if not reply:
        return {"ok": False, "error": "Studio returned no reply text"}
    return {
        "ok": True,
        "latency_ms": latency_ms,
        "status": status,
        "reply": reply,
    }


def parse_pid_arguments(values: Optional[List[str]]) -> Dict[str, int]:
    pids: Dict[str, int] = {}
    for index, value in enumerate(values or [], start=1):
        name, separator, raw = value.partition("=")
        if not separator:
            name, raw = "pid%d" % index, value
        name = name.strip() or "pid%d" % index
        if not raw.strip().isdigit():
            raise ValueError("--pid must be PID or NAME=PID: %s" % value)
        pid = int(raw.strip())
        if pid < 1:
            raise ValueError("--pid must be positive: %s" % value)
        pids[name] = pid
    return pids


def collect(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    state_dir = Path(args.state_dir).expanduser()
    result: Dict[str, Any] = {
        "ok": True,
        "url": args.url.rstrip("/"),
        "state_dir": str(state_dir),
        "memory": None,
        "battery": None,
        "cpu_temperature_c": None,
        "processes": [],
        "chat": None,
        "errors": errors,
    }

    memory = memory_report(read_meminfo())
    result["memory"] = memory
    if memory is None:
        errors.append("memory is unavailable (no readable /proc/meminfo)")

    battery = termux_battery() or battery_from_sysfs()
    result["battery"] = battery
    if battery is None:
        errors.append("battery is unavailable (no Termux:API or readable power_supply)")
    result["cpu_temperature_c"] = cpu_temperature()

    pids = read_state_pids(state_dir)
    try:
        pids.update(parse_pid_arguments(args.pid))
    except ValueError as error:
        errors.append(str(error))
    for name, pid in sorted(pids.items()):
        rss = read_rss(pid)
        result["processes"].append(
            {
                "name": name,
                "pid": pid,
                "rss_kib": rss,
                "rss_mib": round(rss / 1024, 1) if rss is not None else None,
            }
        )

    if not args.no_chat:
        key_path = Path(args.key_file).expanduser() if args.key_file else state_dir / "studio-key"
        key = read_key(key_path)
        if not key:
            chat = {"ok": False, "error": "studio key is missing: %s" % key_path}
        else:
            chat = probe_chat(args.url, key, timeout=args.timeout)
        result["chat"] = chat
        if not chat.get("ok"):
            errors.append("chat: %s" % chat.get("error", "failed"))

    result["ok"] = not errors
    return result


def print_human(result: Dict[str, Any]) -> None:
    print("OffGrid phone benchmark")
    memory = result.get("memory")
    if memory:
        available = memory.get("available_mib")
        if available is None:
            print("memory: %.1f MiB total" % memory["total_mib"])
        else:
            print(
                "memory: %.1f MiB available, %.1f MiB total"
                % (available, memory["total_mib"])
            )
    else:
        print("memory: unavailable")
    battery = result.get("battery")
    if battery:
        details = []
        if "percentage" in battery:
            details.append("%.0f%%" % battery["percentage"])
        for key in ("status", "plugged", "health"):
            if battery.get(key):
                details.append(str(battery[key]))
        if "temperature_c" in battery:
            details.append("%.1f C" % battery["temperature_c"])
        print("battery: " + ", ".join(details))
    else:
        print("battery: unavailable")
    cpu = result.get("cpu_temperature_c")
    if cpu is None:
        print("cpu: unavailable")
    else:
        print("cpu: %.1f C" % cpu)
    for process in result.get("processes", []):
        rss = process.get("rss_mib")
        if rss is None:
            print("%s: pid %s, RSS unavailable" % (process["name"], process["pid"]))
        else:
            print("%s: pid %s, RSS %.1f MiB" % (process["name"], process["pid"], rss))
    chat = result.get("chat")
    if chat is None:
        print("chat: skipped")
    elif chat.get("ok"):
        print(
            "chat: %.1f ms, HTTP %s, %r"
            % (chat["latency_ms"], chat.get("status", 200), chat.get("reply", ""))
        )
    else:
        print("chat: failed: %s" % chat.get("error", "unknown error"))
    for error in result.get("errors", []):
        print("warning: " + error, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure OffGrid memory, battery, process RSS and Studio latency."
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--url", default=DEFAULT_URL, help="Studio base URL")
    parser.add_argument("--key-file", help="Studio access-key file")
    parser.add_argument(
        "--state-dir",
        default=str(DEFAULT_STATE_DIR),
        help="Termux hub state directory",
    )
    parser.add_argument(
        "--pid",
        action="append",
        metavar="NAME=PID",
        help="extra process to measure; may be repeated",
    )
    parser.add_argument(
        "--timeout", type=float, default=30.0, help="chat request timeout in seconds"
    )
    parser.add_argument(
        "--no-chat", action="store_true", help="skip the Studio chat request"
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    result = collect(args)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print_human(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
