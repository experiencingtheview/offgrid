"""Read-only inventory for the phone AR field view.

The phone cannot infer where a Wi-Fi device physically is: an IP address and a
device registry give identity and health, not a bearing.  This module therefore
builds an honest *network HUD* inventory.  The phone draws the components over
its camera feed and opens a full diagnostic sheet for whichever label is chosen.

Two sources are included:

* the machine running Studio (CPU, memory, storage, graphics, network); and
* devices already configured in OffGrid's Home/device registry, with every
  point, reading, range and warning available to the paired phone.

Nothing here writes to a device or exposes a token.  All text is bounded and
sanitized because it is rendered in a browser and may contain adapter errors.
"""

from __future__ import annotations

import ipaddress
import os
import platform
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from . import hardware
from .devices import DeviceError, DeviceManager

MAX_COMPONENTS = 64
MAX_PARTS = 200
MAX_TEXT = 240
_SECRET_PATTERN = re.compile(
    r"(?i)\b(token|api[_-]?key|secret|password|authorization)\b\s*[:=]\s*"
    r"(?:(?:bearer|basic)\s+)?([^\s,;]+)"
)
_URL_USERINFO_PATTERN = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@]+@")


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    raw = str(value if value is not None else "")
    # Bound the input before regex work: adapter errors can inherit a large
    # upstream body, and the browser only ever receives the clipped result.
    raw = raw[: max(512, int(limit) * 4)]
    raw = "".join(character if character.isprintable() else " " for character in raw)
    raw = " ".join(raw.split())
    # Remove URL userinfo before the key/value pass: an adapter error may
    # include a configured URL, and a password there is not a labelled secret.
    raw = _URL_USERINFO_PATTERN.sub(r"\1[redacted]@", raw)
    raw = _SECRET_PATTERN.sub(r"\1=[redacted]", raw)
    return raw[:limit]


def _display_value(value: Any) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.3f}".rstrip("0").rstrip(".")
    if value is None:
        return ""
    return _text(value, 120)


def _status(ok: bool, warning: bool = False) -> str:
    if not ok:
        return "error"
    return "warning" if warning else "ok"


def _part(
    name: str,
    value: Any,
    *,
    label: str = "",
    status: str = "ok",
    detail: str = "",
) -> Dict[str, Any]:
    return {
        "name": _text(name, 80),
        "label": _text(label or name.replace("_", " ").title(), 100),
        "value": _display_value(value),
        "status": status,
        "detail": _text(detail),
    }


def _local_address() -> str:
    """Best-effort LAN address, without sending a packet."""
    for target in ("1.1.1.1", "10.255.255.255"):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.25)
            sock.connect((target, 9))
            candidate = str(sock.getsockname()[0])
            address = ipaddress.ip_address(candidate)
            if address.is_private and not address.is_loopback:
                return candidate
        except (OSError, ValueError):
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    try:
        candidate = socket.gethostbyname(socket.gethostname())
        address = ipaddress.ip_address(candidate)
        return candidate if address.is_private else ""
    except (OSError, ValueError):
        return ""


def _interfaces() -> List[str]:
    try:
        return sorted({name for _, name in socket.if_nameindex() if name})[:24]
    except (AttributeError, OSError):
        return []


def _memory_available_gb() -> float:
    if platform.system() != "Linux":
        return 0.0
    try:
        lines = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0.0
    for key in ("MemAvailable:", "MemFree:"):
        for line in lines:
            if line.startswith(key):
                parts = line.split()
                try:
                    return round(float(parts[1]) / (1024 ** 2), 1)
                except (IndexError, ValueError):
                    break
    return 0.0


def _endpoint(raw: Any) -> str:
    """Return a token-free endpoint label from a device registry entry.

    Device entries may be HTTP URLs or bare Modbus host/port values.  Never
    echo userinfo, a query string, a fragment or a malformed port: those can
    carry credentials and a bad port used to raise a ValueError here.
    """
    value = str(raw or "").strip()
    value = "".join(ch if ch.isprintable() else " " for ch in value)[:300]
    if not value:
        return ""
    try:
        bare_address = ipaddress.ip_address(value)
    except ValueError:
        bare_address = None
    if bare_address is not None:
        return _text(str(bare_address), 120)
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""

    if "://" in value:
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            return ""
        host = parsed.hostname or ""
        if not host:
            return ""
        try:
            port = parsed.port
        except ValueError:
            port = None
        host_text = f"[{host}]" if ":" in host else host
        return _text(
            f"{scheme}://{host_text}" + (f":{port}" if port else ""),
            120,
        )

    # Bare host or host:port (typical for Modbus).  urlsplit with a synthetic
    # authority removes userinfo and any accidental path/query before display.
    try:
        authority = urlsplit("//" + value)
    except ValueError:
        return ""
    host = authority.hostname or ""
    if not host:
        return ""
    try:
        port = authority.port
    except ValueError:
        port = None
    host_text = f"[{host}]" if ":" in host else host
    return _text(host_text + (f":{port}" if port else ""), 120)


def _system_components(root: Path) -> Tuple[List[Dict[str, Any]], List[str]]:
    capability = hardware.probe(str(root))
    warnings: List[str] = []
    if capability.ram_gb <= 0:
        warnings.append("Memory size was not reported by this platform.")
    if capability.disk_free_gb <= 0:
        warnings.append("Free disk space was not reported for this workspace.")

    disk_total = 0
    disk_free = 0
    try:
        usage = shutil.disk_usage(str(root))
        disk_total = usage.total
        disk_free = usage.free
    except OSError:
        pass
    available_ram = _memory_available_gb()
    network_address = _local_address()
    interfaces = _interfaces()

    cpu = {
        "id": "system:cpu",
        "source": "system",
        "kind": "cpu",
        "name": "Processor",
        "subtitle": "This system",
        "status": _status(bool(capability.cpu_model), warning=not capability.cpu_model),
        "summary": f"{capability.cpu_count} logical cores"
        + (f" · {capability.cpu_model}" if capability.cpu_model else ""),
        "parts": [
            _part("model", capability.cpu_model or "Not reported", label="Model"),
            _part("logical_cores", capability.cpu_count, label="Logical cores"),
            _part("architecture", capability.machine, label="Architecture"),
            _part("tier", capability.tier, label="Capability tier"),
        ],
        "diagnostics": {
            "checked": 4,
            "errors": 0 if capability.cpu_model else 1,
            "warnings": 0 if capability.cpu_model else 1,
            "summary": f"{capability.cpu_count} logical cores measured",
        },
    }
    memory = {
        "id": "system:memory",
        "source": "system",
        "kind": "memory",
        "name": "Memory",
        "subtitle": "This system",
        "status": _status(capability.ram_gb > 0, warning=available_ram == 0),
        "summary": f"{capability.ram_gb:g} GB total"
        + (f" · {available_ram:g} GB available" if available_ram else ""),
        "parts": [
            _part("total", f"{capability.ram_gb:g} GB", label="Total RAM"),
            _part(
                "available",
                f"{available_ram:g} GB" if available_ram else "Not reported",
                label="Available RAM",
                status="ok" if available_ram else "warning",
            ),
            _part("tier", capability.tier, label="Capability tier"),
        ],
        "diagnostics": {
            "checked": 3,
            "errors": 0 if capability.ram_gb > 0 else 1,
            "warnings": 0 if available_ram else 1,
            "summary": (
                f"{capability.ram_gb:g} GB total RAM"
                if capability.ram_gb
                else "RAM size unavailable"
            ),
        },
    }
    storage = {
        "id": "system:storage",
        "source": "system",
        "kind": "storage",
        "name": "Storage",
        "subtitle": "This system",
        "status": _status(disk_total > 0, warning=disk_free <= 0),
        "summary": f"{disk_free / 1024 ** 3:.1f} GB free"
        if disk_total
        else "Disk usage unavailable",
        "parts": [
            _part(
                "total",
                f"{disk_total / 1024 ** 3:.1f} GB" if disk_total else "Not reported",
                label="Workspace volume",
            ),
            _part(
                "free",
                f"{disk_free / 1024 ** 3:.1f} GB" if disk_total else "Not reported",
                label="Free space",
                status="ok" if disk_free > 0 else "warning",
            ),
            _part("workspace", root.name or "workspace", label="Workspace"),
        ],
        "diagnostics": {
            "checked": 3,
            "errors": 0 if disk_total else 1,
            "warnings": 0 if disk_free > 0 else 1,
            "summary": (
                f"{disk_free / 1024 ** 3:.1f} GB free"
                if disk_total
                else "Disk usage unavailable"
            ),
        },
    }
    graphics = {
        "id": "system:graphics",
        "source": "system",
        "kind": "graphics",
        "name": "Graphics",
        "subtitle": "This system",
        "status": "ok" if capability.accelerators else "warning",
        "summary": ", ".join(capability.accelerators) if capability.accelerators else "CPU only",
        "parts": [
            _part(
                "accelerators",
                ", ".join(capability.accelerators) if capability.accelerators else "None detected",
                label="Accelerators",
                status="ok" if capability.accelerators else "warning",
            ),
            _part(
                "vram",
                f"{capability.vram_gb:g} GB" if capability.vram_gb else "Not reported",
                label="Dedicated VRAM",
            ),
        ],
        "diagnostics": {
            "checked": 2,
            "errors": 0,
            "warnings": 0 if capability.accelerators else 1,
            "summary": "Hardware acceleration was not detected",
        },
    }
    network = {
        "id": "system:network",
        "source": "system",
        "kind": "network",
        "name": "Network",
        "subtitle": "On this local network",
        "status": "ok" if network_address else "warning",
        "summary": _text(network_address or "No private LAN address", 80),
        "parts": [
            _part("address", network_address or "Not reported", label="LAN address"),
            _part("hostname", socket.gethostname(), label="Hostname"),
            _part("interfaces", ", ".join(interfaces) if interfaces else "Not reported", label="Interfaces"),
            _part("phone_link", "Paired over the local network", label="Phone link"),
        ],
        "diagnostics": {
            "checked": 4,
            "errors": 0 if network_address else 1,
            "warnings": 0 if network_address else 1,
            "summary": "Network identity is local-only",
        },
    }
    platform_component = {
        "id": "system:platform",
        "source": "system",
        "kind": "platform",
        "name": "Platform",
        "subtitle": "This system",
        "status": "ok",
        "summary": _text(f"{capability.os_name} {capability.machine}", 100),
        "parts": [
            _part("os", capability.os_name, label="Operating system"),
            _part("machine", capability.machine, label="Architecture"),
            _part("python", platform.python_version(), label="Python"),
            _part("android", "Yes" if capability.android else "No", label="Android/Termux"),
        ],
        "diagnostics": {
            "checked": 4,
            "errors": 0,
            "warnings": 0,
            "summary": _text(capability.line()),
        },
    }
    return [cpu, memory, storage, graphics, network, platform_component], warnings


def _local_host(host: str) -> bool:
    """True for a loopback/private address or a local-only hostname."""
    value = str(host or "").strip().strip("[]").lower().rstrip(".")
    if not value:
        return False
    if value == "localhost":
        return True
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        # Do not resolve names here: an AR request must never trigger DNS or
        # contact a public host.  mDNS/single-label names are local by design.
        return value.endswith(".local") or "." not in value
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if str(address) in ("169.254.169.254", "100.100.100.200", "fd00:ec2::254"):
        return False
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_loopback or address.is_link_local:
        return True
    return bool(address.is_private and not address.is_reserved)


def _local_device(device: Any) -> bool:
    """Only advertise devices that actually belong to this local network."""
    if device.adapter == "simulator":
        return True
    if device.adapter == "modbus":
        return _local_host(str(device.config.get("host") or ""))
    if device.adapter in ("homeassistant", "http"):
        try:
            parsed = urlsplit(str(device.config.get("url") or ""))
        except ValueError:
            return False
        return _local_host(parsed.hostname or "")
    return False


def _device_components(manager: DeviceManager) -> Tuple[List[Dict[str, Any]], List[str], int]:
    warnings: List[str] = [_text(item) for item in manager.warnings if _text(item)]
    all_devices = list(manager.devices.values())
    local_devices = [device for device in all_devices if _local_device(device)]
    skipped = len(all_devices) - len(local_devices)
    if skipped:
        warnings.append(
            f"{skipped} configured device{'s' if skipped != 1 else ''} outside the local network "
            "were not included in the field view."
        )
    if not local_devices:
        return [], warnings, 0
    readings = []
    for device in local_devices:
        try:
            readings.extend(manager.read(device.name))
        except DeviceError as exc:
            warnings.append(_text(str(exc)))
        except Exception as exc:  # noqa: BLE001 - one broken device must not hide the rest
            warnings.append(f"Device {device.name} diagnostics failed: {_text(str(exc))}")

    by_point = {(item.device, item.point): item for item in readings}
    components: List[Dict[str, Any]] = []
    checked = 0
    for device in local_devices[:MAX_COMPONENTS]:
        parts: List[Dict[str, Any]] = []
        errors = 0
        range_warnings = 0
        for point in list(device.points.values())[:MAX_PARTS]:
            reading = by_point.get((device.name, point.name))
            ok = bool(reading and reading.ok)
            checked += 1
            detail = _text(reading.detail if reading else "No reading")
            value = _display_value(reading.value) if ok else ""
            numeric = (
                reading is not None
                and ok
                and isinstance(reading.value, (int, float))
                and not isinstance(reading.value, bool)
            )
            if numeric and point.minimum is not None and reading.value < point.minimum:
                range_warnings += 1
                detail = f"Below safe range {point.range_note()}"
            elif numeric and point.maximum is not None and reading.value > point.maximum:
                range_warnings += 1
                detail = f"Above safe range {point.range_note()}"
            if not ok:
                errors += 1
            access = "read/write" if point.writable else "read-only"
            if point.dangerous:
                access += " · dangerous"
            parts.append(
                {
                    "name": _text(point.name, 80),
                    "label": _text(point.description or point.name.replace("_", " ").title(), 100),
                    "kind": _text(point.kind, 40),
                    "value": value,
                    "unit": _text(point.unit, 20),
                    "status": _status(ok, warning=bool(detail and "range" in detail.lower())),
                    "ok": ok,
                    "detail": detail,
                    "range": _text(point.range_note(), 40),
                    "access": access,
                    "writable": bool(point.writable),
                    "dangerous": bool(point.dangerous),
                    "updated_at": round(reading.at, 3) if reading else 0,
                }
            )
        status = "error" if errors else ("warning" if range_warnings else "ok")
        summary = f"{len(parts)} parts · {device.adapter}"
        if errors:
            summary += f" · {errors} error{'s' if errors != 1 else ''}"
        elif range_warnings:
            summary += f" · {range_warnings} range warning{'s' if range_warnings != 1 else ''}"
        components.append(
            {
                "id": f"device:{device.name}",
                "source": "wifi",
                "kind": "device",
                "name": _text(device.name, 80),
                "subtitle": _text(device.adapter, 80),
                "status": status,
                "summary": _text(summary, 160),
                "parts": parts,
                "network": {
                    "adapter": _text(device.adapter, 40),
                    "endpoint": _endpoint(device.config.get("url") or device.config.get("host")),
                    "same_wifi": True,
                },
                "diagnostics": {
                    "checked": len(parts),
                    "errors": errors,
                    "warnings": range_warnings,
                    "summary": summary,
                },
            }
        )
    return components, warnings, checked


def snapshot(
    root: Path,
    manager: DeviceManager,
    *,
    phone_address: str = "",
    phone_port: int = 0,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Build the bounded, token-free payload used by the phone field view."""
    root = Path(root)
    system, system_warnings = _system_components(root)
    devices, device_warnings, checked = _device_components(manager)
    components = (system + devices)[:MAX_COMPONENTS]
    errors = sum(int(item.get("diagnostics", {}).get("errors", 0)) for item in components)
    warnings = sum(int(item.get("diagnostics", {}).get("warnings", 0)) for item in components)
    all_warnings = [_text(item) for item in (system_warnings + device_warnings)]
    return {
        "app": "OffGrid AR",
        "version": 1,
        "generated_at": round(float(now if now is not None else time.time()), 3),
        "phone": {
            "address": _text(phone_address, 80),
            "port": int(phone_port or 0),
            "same_wifi": bool(phone_address),
            "camera_note": (
                "Live camera needs a secure (HTTPS) page. A camera snapshot works "
                "over the local HTTP page."
            ),
        },
        "policy": manager.policy,
        "connected": bool(devices),
        "components": components,
        "summary": {
            "components": len(components),
            "system_components": len(system),
            "wifi_components": len(devices),
            "parts_checked": checked,
            "errors": errors,
            "warnings": warnings,
        },
        "warnings": all_warnings[:24],
        "message": (
            "This is a read-only network HUD built from this computer and configured local devices. "
            "Physical direction is not known; select a label for its full parts and readings."
        ),
    }


__all__ = ["snapshot", "MAX_COMPONENTS", "MAX_PARTS"]
