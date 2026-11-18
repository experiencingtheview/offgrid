"""First-run checks that run before setup downloads anything.

The setup page is used on unknown machines: a locked-down work laptop, a
machine with a nearly full drive, a Mac with a quarantined download, or a
Windows PC whose download was blocked by Mark-of-the-Web.  A failed download is
a poor way to discover those things, so this module performs a small,
side-effect-free (apart from creating the folders setup will use) inspection
and returns a report the page can show and copy.

The checks deliberately do not need a model, an account or an API key.  The
HTTPS checks use HEAD requests only; they never download a payload.
"""

from __future__ import annotations

import errno
import os
import platform
import re
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import __version__

PASS = "pass"
WARN = "warn"
FAIL = "fail"
SKIP = "skip"

# Conservative fallback for direct preflight calls.  Setup passes the sum of
# the engine's 1 GB and the selected model's requirement, so it cannot approve a
# run that the second download would reject.
REQUIRED_FREE_BYTES = 4 * 1024 ** 3
MODEL_PORTS = (8089, 8090, 8091, 8092)
TLS_URLS = ("https://github.com", "https://huggingface.co")
TLS_TIMEOUT = 5.0
USER_AGENT = f"offgrid-preflight/{__version__}"

SUPPORTED_TARGETS = frozenset(
    {
        ("linux", "x64"),
        ("linux", "arm64"),
        ("darwin", "arm64"),
        ("darwin", "x64"),
        ("windows", "x64"),
        ("windows", "arm64"),
    }
)
_PLATFORM_NAMES = {"linux": "Linux", "darwin": "macOS", "windows": "Windows"}
_ARCH_NAMES = {"x64": "Intel/AMD 64-bit", "arm64": "ARM64"}


def _human_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Check:
    """One preflight finding, in the form the page and copied report need."""

    key: str
    label: str
    status: str
    detail: str
    fix: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "detail": self.detail,
            "fix": self.fix,
        }


@dataclass(frozen=True)
class PreflightReport:
    checks: Tuple[Check, ...]
    checked_at: str
    context: Dict[str, str] = field(default_factory=dict)

    @property
    def failures(self) -> Tuple[Check, ...]:
        return tuple(check for check in self.checks if check.status == FAIL)

    @property
    def warnings(self) -> Tuple[Check, ...]:
        return tuple(check for check in self.checks if check.status == WARN)

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def summary(self) -> str:
        failures = len(self.failures)
        warnings = len(self.warnings)
        if failures:
            noun = "problem" if failures == 1 else "problems"
            return f"{failures} {noun} must be fixed before setup can download anything."
        if warnings:
            noun = "warning" if warnings == 1 else "warnings"
            return f"Setup can continue with {warnings} {noun}."
        return "All checks passed."

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "blocked": not self.ok,
            "summary": self.summary,
            "checked_at": self.checked_at,
            "checks": [check.as_dict() for check in self.checks],
            "context": dict(self.context),
            "report": self.as_text(),
        }

    def as_text(self) -> str:
        """A plain-text report safe to paste into an issue or support message."""
        lines = [
            "OffGrid first-run diagnostics",
            f"Generated: {self.checked_at}",
            f"Version: {self.context.get('version', __version__)}",
            f"Platform: {self.context.get('platform', 'unknown')}",
            f"Python: {self.context.get('python', 'unknown')}",
            f"App folder: {self.context.get('app_folder', 'unknown')}",
            f"Workspace: {self.context.get('workspace', 'unknown')}",
            f"Model: {self.context.get('model', 'unknown')}",
            "",
            f"Result: {'BLOCKED' if self.failures else ('OK with warnings' if self.warnings else 'OK')}",
            self.summary,
            "",
        ]
        for check in self.checks:
            lines.append(f"[{check.status.upper()}] {check.label}: {check.detail}")
            if check.fix:
                lines.append(f"       fix: {check.fix}")
        lines.extend(
            [
                "",
                "This report contains paths, versions and check results only.",
                "It does not contain model data, prompts or proxy credentials.",
            ]
        )
        return "\n".join(lines)


def failed_report(
    message: str,
    *,
    app_root: Path,
    workspace: Path,
    model_label: str = "Qwen2.5-Coder 0.5B",
) -> PreflightReport:
    """Turn an unexpected preflight crash into a usable, blockable report."""
    check = Check(
        "preflight",
        "Preflight",
        FAIL,
        f"the checks could not finish: {_redact_text(message)}",
        "Close OffGrid and open it again. If this repeats, copy this report "
        "and include it with your support message.",
    )
    return PreflightReport(
        (check,),
        _now(),
        {
            "version": __version__,
            "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "python": platform.python_version(),
            "app_folder": str(app_root),
            "workspace": str(workspace),
            "model": model_label,
        },
    )


# ---------------------------------------------------------------------------
# individual checks
# ---------------------------------------------------------------------------
def check_architecture(
    *,
    system: Optional[str] = None,
    machine: Optional[str] = None,
    pointer_bits: Optional[int] = None,
    supported: Iterable[Tuple[str, str]] = SUPPORTED_TARGETS,
) -> Check:
    """Reject an OS/CPU combination the pinned engine cannot run on."""
    raw_system = (system or platform.system()).strip().lower()
    os_name = {
        "linux": "linux",
        "darwin": "darwin",
        "windows": "windows",
    }.get(raw_system, raw_system)
    raw_machine = (machine or platform.machine()).strip().lower()
    arch = (
        "arm64"
        if raw_machine in ("arm64", "aarch64")
        else "x64"
        if raw_machine in ("x86_64", "amd64", "x64")
        else raw_machine
    )
    bits = pointer_bits if pointer_bits is not None else struct.calcsize("P") * 8
    supported_set = set(supported)
    os_label = _PLATFORM_NAMES.get(os_name, raw_system or "unknown")
    arch_label = _ARCH_NAMES.get(arch, raw_machine or "unknown")

    if os_name not in ("linux", "darwin", "windows"):
        return Check(
            "architecture",
            "Operating system and CPU",
            FAIL,
            f"{os_label} on {arch_label} is not a supported setup target.",
            "Use 64-bit Windows, macOS or Linux on an Intel/AMD or ARM64 computer. "
            "Alternatively, start an existing Ollama, LM Studio or llama.cpp server "
            "and choose “Check again”.",
        )
    if arch not in ("x64", "arm64"):
        return Check(
            "architecture",
            "Operating system and CPU",
            FAIL,
            f"{os_label} on {arch_label} is not a supported CPU architecture.",
            "Use a 64-bit Intel/AMD or ARM64 computer. Alternatively, start an "
            "existing Ollama, LM Studio or llama.cpp server and choose “Check again”.",
        )
    if bits != 64:
        return Check(
            "architecture",
            "Operating system and CPU",
            FAIL,
            f"OffGrid is running in {bits}-bit Python on {os_label} {arch_label}.",
            "Use the 64-bit OffGrid launcher or install 64-bit Python, then open "
            "setup again. Alternatively, start an existing local AI server.",
        )
    if (os_name, arch) not in supported_set:
        return Check(
            "architecture",
            "Operating system and CPU",
            FAIL,
            f"No pinned AI engine is available for {os_label} on {arch_label}.",
            "Use a supported 64-bit Intel/AMD or ARM64 computer, or install Ollama "
            "from ollama.com/download and choose “Check again”.",
        )
    return Check(
        "architecture",
        "Operating system and CPU",
        PASS,
        f"{os_label} on {arch_label} ({bits}-bit) is supported.",
    )


def _nearest_existing(path: Path) -> Path:
    candidate = Path(path)
    while not candidate.exists() and candidate.parent != candidate:
        candidate = candidate.parent
    return candidate


def check_disk(
    app_root: Path,
    *,
    downloads_dir: Optional[Path] = None,
    models_dir: Optional[Path] = None,
    runtime_dir: Optional[Path] = None,
    required_bytes: int = REQUIRED_FREE_BYTES,
) -> Check:
    """Check every location the downloader will write to."""
    root = Path(app_root)
    targets = [
        ("app folder", root),
        ("download folder", Path(downloads_dir) if downloads_dir else root / ".downloads"),
        ("model folder", Path(models_dir) if models_dir else root / "models"),
        ("engine folder", Path(runtime_dir) if runtime_dir else root / "runtime" / "llama"),
    ]
    readings: List[Tuple[str, Path, int]] = []
    unknown: List[Tuple[str, Path, str]] = []
    seen = set()
    for label, target in targets:
        probe = _nearest_existing(target)
        identity = str(probe.resolve()) if probe.exists() else str(probe)
        if identity in seen:
            continue
        seen.add(identity)
        try:
            free = int(shutil.disk_usage(str(probe)).free)
        except (OSError, ValueError) as exc:
            unknown.append((label, probe, str(exc)))
            continue
        readings.append((label, probe, free))

    short = [reading for reading in readings if reading[2] < required_bytes]
    if short:
        _label, probe, free = min(short, key=lambda item: item[2])
        return Check(
            "disk",
            "Disk space",
            FAIL,
            f"Only {_human_bytes(free)} is free at {probe}; setup needs about "
            f"{_human_bytes(required_bytes)} for the engine and starter model.",
            "Free some disk space, move OffGrid to a drive with more room, or "
            "remove old downloads from the OffGrid .downloads folder, then "
            "choose “Check again”.",
        )
    if not readings:
        detail = "; ".join(f"{label} at {path} ({error})" for label, path, error in unknown)
        return Check(
            "disk",
            "Disk space",
            WARN,
            f"Free space could not be read ({detail}).",
            "Continue only if this folder has at least "
            f"{_human_bytes(required_bytes)} free. Setup will check again before "
            "each download.",
        )
    _label, probe, free = min(readings, key=lambda item: item[2])
    detail = (
        f"{_human_bytes(free)} is free at {probe}; setup needs about "
        f"{_human_bytes(required_bytes)}."
    )
    if unknown:
        detail += " Some download folders could not be checked."
    return Check("disk", "Disk space", PASS if not unknown else WARN, detail)


def _write_probe(path: Path) -> None:
    """Create and remove a small file, which is the only reliable write test."""
    target = Path(path)
    if target.exists() and not target.is_dir():
        raise NotADirectoryError(f"{target} is not a folder")
    target.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".offgrid-preflight-", dir=str(target))
    try:
        os.write(descriptor, b"ok")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
        try:
            os.unlink(name)
        except OSError:
            pass


def check_writable(
    app_root: Path,
    workspace: Path,
    *,
    downloads_dir: Optional[Path] = None,
    models_dir: Optional[Path] = None,
    runtime_dir: Optional[Path] = None,
    probe: Callable[[Path], None] = _write_probe,
) -> Check:
    """Check that setup can create the folders it will write into."""
    root = Path(app_root)
    targets: List[Tuple[str, Path]] = [
        ("app folder", root),
        ("download folder", Path(downloads_dir) if downloads_dir else root / ".downloads"),
        ("model folder", Path(models_dir) if models_dir else root / "models"),
        ("engine folder", Path(runtime_dir) if runtime_dir else root / "runtime" / "llama"),
        ("work folder", Path(workspace)),
    ]
    failures: List[Tuple[str, Path, str]] = []
    okay: List[Tuple[str, Path]] = []
    seen = set()
    for label, target in targets:
        identity = str(target)
        if identity in seen:
            continue
        seen.add(identity)
        try:
            probe(target)
        except (OSError, ValueError) as exc:
            failures.append((label, target, str(exc)))
        else:
            okay.append((label, target))

    if failures:
        details = "; ".join(f"{label} at {path} ({error})" for label, path, error in failures)
        return Check(
            "folders",
            "Writable folders",
            FAIL,
            f"These folders cannot be written: {details}.",
            "Move the OffGrid folder somewhere your user owns (for example your "
            "home or Documents folder, not Program Files) and choose a work "
            "folder you can write to. Then open setup again.",
        )
    detail = "Setup can write to " + ", ".join(str(path) for _label, path in okay) + "."
    return Check("folders", "Writable folders", PASS, detail)


def _quarantine_targets(app_root: Path) -> List[Path]:
    root = Path(app_root)
    targets: List[Path] = []
    if root.exists():
        targets.append(root)

    def add(path: Path) -> None:
        if path.is_file() and path not in targets:
            targets.append(path)

    for name in ("OffGrid.bat", "OffGrid.command", "OffGrid.sh", "offgrid.pyz", "OffGrid.pyz"):
        add(root / name)
    for folder_name in ("launch", "scripts"):
        folder = root / folder_name
        try:
            children = sorted(folder.iterdir())
        except OSError:
            continue
        for child in children:
            if child.suffix.lower() in (".bat", ".cmd", ".ps1", ".sh", ".command", ".py"):
                add(child)
    return targets


def _mac_has_quarantine(path: Path) -> bool:
    getxattr = getattr(os, "getxattr", None)
    if getxattr is not None:
        try:
            getxattr(str(path), "com.apple.quarantine")
            return True
        except TypeError:
            # Very old Python builds used a different keyword signature.
            try:
                getxattr(str(path), "com.apple.quarantine", follow_symlinks=True)
                return True
            except OSError:
                return False
        except OSError as exc:
            missing = {
                errno.ENOENT,
                getattr(errno, "ENODATA", 61),
                getattr(errno, "ENOATTR", 61),
                getattr(errno, "ENOTSUP", 45),
            }
            if exc.errno in missing:
                return False
            # An unreadable attribute should not turn into a scary quarantine
            # warning.  The regular launch still reports a real failure.
            return False
    xattr = shutil.which("xattr")
    if not xattr:
        return False
    try:
        result = subprocess.run(
            [xattr, "-p", "com.apple.quarantine", str(path)],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _windows_zone_text(path: Path) -> str:
    try:
        with open(str(path) + ":Zone.Identifier", "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(8192)
    except (OSError, ValueError):
        return ""


def check_quarantine(
    app_root: Path,
    *,
    system: Optional[str] = None,
    mac_has_quarantine: Callable[[Path], bool] = _mac_has_quarantine,
    zone_text: Callable[[Path], str] = _windows_zone_text,
) -> Check:
    """Detect macOS quarantine and Windows Mark-of-the-Web on launch files."""
    raw_system = (system or platform.system()).strip().lower()
    if raw_system == "darwin":
        marked = [path for path in _quarantine_targets(app_root) if mac_has_quarantine(path)]
        if not marked:
            return Check(
                "quarantine",
                "Quarantine and download markings",
                PASS,
                "No macOS quarantine attribute was found on the OffGrid launchers.",
            )
        names = ", ".join(path.name for path in marked[:4])
        if len(marked) > 4:
            names += f" and {len(marked) - 4} more"
        return Check(
            "quarantine",
            "Quarantine and download markings",
            WARN,
            f"macOS still marks these downloaded files as quarantined: {names}.",
            f'Run: xattr -dr com.apple.quarantine "{Path(app_root)}" '
            "then open OffGrid again. You can also right-click the app and "
            "choose Open once.",
        )
    if raw_system == "windows":
        marked = [
            path
            for path in _quarantine_targets(app_root)
            if zone_text(path).strip()
        ]
        if not marked:
            return Check(
                "quarantine",
                "Quarantine and download markings",
                PASS,
                "No Mark-of-the-Web was found on the OffGrid launchers.",
            )
        names = ", ".join(path.name for path in marked[:4])
        if len(marked) > 4:
            names += f" and {len(marked) - 4} more"
        return Check(
            "quarantine",
            "Quarantine and download markings",
            WARN,
            f"Windows still marks these downloaded files as coming from the internet: {names}.",
            "Right-click the downloaded zip, choose Properties, tick Unblock, "
            "then extract it again. For an extracted folder, run: "
            f'powershell -NoProfile -Command "Get-ChildItem -LiteralPath '
            f"'{Path(app_root)}' -Recurse | Unblock-File\"",
        )
    return Check(
        "quarantine",
        "Quarantine and download markings",
        SKIP,
        "macOS quarantine and Windows Mark-of-the-Web do not apply on this system.",
    )


def _redact_text(value: str) -> str:
    """Keep credentials from a proxy URL out of a copied report."""
    return re.sub(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^\s/@]+@", r"\1***@", value or "")


def _proxy_label(value: str) -> str:
    raw = (value or "").strip()
    candidate = raw if "://" in raw else "http://" + raw
    try:
        parsed = urllib.parse.urlsplit(candidate)
        host = parsed.hostname or ""
    except ValueError:
        return "(invalid)"
    if not host:
        return "(invalid)"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        return "(invalid)"
    suffix = f":{port}" if port else ""
    return f"{parsed.scheme or 'http'}://{host}{suffix}"


def _proxy_settings() -> Dict[str, str]:
    try:
        raw = urllib.request.getproxies()
    except Exception:  # noqa: BLE001 - environment lookup must not break setup
        raw = {}
    if not isinstance(raw, dict) or not raw:
        raw = {}
        for key, names in (
            ("https", ("HTTPS_PROXY", "https_proxy")),
            ("http", ("HTTP_PROXY", "http_proxy")),
            ("all", ("ALL_PROXY", "all_proxy")),
        ):
            for name in names:
                value = os.environ.get(name)
                if value:
                    raw[key] = value
                    break
    settings: Dict[str, str] = {}
    for key in ("https", "http", "all"):
        value = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(value, str) and value.strip():
            settings[key] = value.strip()
    return settings


def check_proxy(*, settings: Optional[Dict[str, str]] = None) -> Check:
    """Validate the proxy Python will use for HTTPS downloads."""
    proxies = _proxy_settings() if settings is None else dict(settings)
    if not proxies:
        return Check(
            "proxy",
            "Proxy settings",
            PASS,
            "No HTTP proxy is configured; downloads will connect directly.",
        )

    problems: List[str] = []
    labels: List[str] = []
    schemes: Dict[str, str] = {}
    for key in ("https", "http", "all"):
        value = proxies.get(key, "")
        if not value:
            continue
        if any(character.isspace() for character in value):
            problems.append(f"{key} proxy is malformed (contains whitespace)")
            continue
        label = _proxy_label(value)
        labels.append(f"{key} via {label}")
        raw = value if "://" in value else "http://" + value
        try:
            parsed = urllib.parse.urlsplit(raw)
            hostname = parsed.hostname
            parsed.port  # validate the port; raises ValueError when malformed
        except ValueError as exc:
            problems.append(f"{key} proxy is malformed ({_redact_text(str(exc))})")
            continue
        scheme = (parsed.scheme or "http").lower()
        schemes[key] = scheme
        if scheme not in ("http", "https"):
            problems.append(
                f"{key} proxy uses unsupported scheme {scheme!r}; "
                "Python's downloader supports HTTP and HTTPS proxies"
            )
            continue
        if not hostname:
            problems.append(f"{key} proxy is malformed (missing hostname)")

    if problems:
        return Check(
            "proxy",
            "Proxy settings",
            FAIL,
            "; ".join(problems) + ".",
            "Fix or remove HTTPS_PROXY, HTTP_PROXY or ALL_PROXY, or correct the "
            "system proxy settings, then choose “Check again”. Keep credentials "
            "out of this report; they are hidden here automatically.",
        )

    if "https" not in schemes and "all" not in schemes:
        return Check(
            "proxy",
            "Proxy settings",
            WARN,
            "An HTTP proxy is configured, but HTTPS downloads are not set to use it.",
            "Set HTTPS_PROXY (or ALL_PROXY) to the same proxy if direct HTTPS is "
            "blocked. Otherwise no change is needed.",
        )
    return Check(
        "proxy",
        "Proxy settings",
        PASS,
        "Using " + ", ".join(labels) + " (credentials hidden).",
    )


def _tls_probe(url: str, timeout: float) -> int:
    """Make a certificate-verified HEAD request, without downloading a body."""
    request = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(getattr(response, "status", 200))
    except urllib.error.HTTPError as exc:
        # A 403/404 still proves that DNS, TCP, proxy CONNECT and TLS worked.
        try:
            exc.close()
        except Exception:
            pass
        return int(exc.code)


def _tls_error(url: str, exc: BaseException) -> Tuple[str, str]:
    reason = getattr(exc, "reason", None) or exc
    text = _redact_text(str(reason) or exc.__class__.__name__)
    lowered = text.lower()
    cert_words = ("certificate verify failed", "certificate_verify_failed", "certificate is not trusted")
    if isinstance(reason, ssl.SSLCertVerificationError) or any(
        word in lowered for word in cert_words
    ):
        return (
            f"TLS certificate verification failed for {url}: {text}",
            "Check the computer date and time. If a company proxy inspects HTTPS, "
            "install its root certificate or unset HTTPS_PROXY, then choose "
            "“Check again”.",
        )
    if isinstance(reason, ssl.SSLError) or "ssl" in lowered or "tls" in lowered:
        return (
            f"TLS handshake failed for {url}: {text}",
            "Update the system date and time and try again. If this network uses "
            "TLS inspection, add its root certificate or use a different network.",
        )
    if "proxy" in lowered or "tunnel" in lowered:
        return (
            f"the HTTPS proxy could not connect for {url}: {text}",
            "Check HTTPS_PROXY, HTTP_PROXY and ALL_PROXY (including the host, "
            "port and credentials), then choose “Check again”.",
        )
    return (
        f"could not reach {url}: {text}",
        "Check the internet connection, firewall and proxy settings, then "
        "choose “Check again”. Setup needs GitHub and Hugging Face for its "
        "two downloads.",
    )


def check_tls(
    urls: Sequence[str] = TLS_URLS,
    *,
    timeout: float = TLS_TIMEOUT,
    probe: Callable[[str, float], int] = _tls_probe,
) -> Check:
    """Check HTTPS certificates and connectivity without downloading payloads."""
    failures: List[str] = []
    fixes: List[str] = []
    passed: List[str] = []
    for url in urls:
        try:
            code = int(probe(url, timeout) or 0)
        except urllib.error.HTTPError as exc:
            # A normal 403/404 still proves that DNS, TCP, proxy CONNECT and
            # TLS worked.  A 407 is the proxy refusing the CONNECT request, so
            # the download itself would fail and must not be reported as okay.
            code = int(getattr(exc, "code", 0) or 0)
            try:
                exc.close()
            except Exception:
                pass
        except Exception as exc:  # noqa: BLE001 - classify network errors for the page
            detail, fix = _tls_error(url, exc)
            failures.append(detail)
            fixes.append(fix)
            continue
        if code == 407:
            failures.append(
                f"the HTTPS proxy requires authentication for {url} (HTTP 407)"
            )
            fixes.append(
                "Check the username and password in HTTPS_PROXY, HTTP_PROXY "
                "or ALL_PROXY, then choose “Check again”."
            )
        else:
            passed.append(urllib.parse.urlsplit(url).hostname or url)
    if failures:
        return Check(
            "tls",
            "HTTPS and certificates",
            FAIL,
            "; ".join(failures) + ".",
            fixes[0] if fixes else "Check the internet connection and try again.",
        )
    return Check(
        "tls",
        "HTTPS and certificates",
        PASS,
        "Certificate-verified HTTPS connections work for " + ", ".join(passed) + ".",
    )


def _port_available(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(timeout)
        try:
            sock.bind((host, int(port)))
        except OSError:
            return False
    return True


def check_ports(
    *,
    model_ports: Sequence[int] = MODEL_PORTS,
    available: Callable[[int], bool] = _port_available,
) -> Check:
    """Report occupied model ports, and block when every model port is full.

    The setup page deliberately chooses a free port for itself, so checking
    that port here would only report the running setup server as a conflict.
    The local model server is the one that needs a fixed range.
    """
    busy: List[int] = []
    unknown: List[str] = []
    for port in model_ports:
        try:
            if not available(int(port)):
                busy.append(int(port))
        except OSError as exc:
            unknown.append(f"{port} ({exc})")
    model_busy = [port for port in model_ports if port in busy]
    model_free = [port for port in model_ports if port not in busy]

    if not model_free:
        return Check(
            "ports",
            "Local ports",
            FAIL,
            f"No local AI port ({', '.join(str(port) for port in model_ports)}) is free. "
            "Setup cannot start the model server.",
            "Close the program using those ports, or start an existing local AI "
            "server and choose “Check again”.",
        )
    if busy or unknown:
        reasons: List[str] = []
        if model_busy:
            reasons.append(
                f"port{'s' if len(model_busy) != 1 else ''} "
                f"{', '.join(str(port) for port in model_busy)} "
                f"{'are' if len(model_busy) != 1 else 'is'} in use "
                f"(setup can use {model_free[0]})"
            )
        if unknown:
            reasons.append("some ports could not be checked: " + ", ".join(unknown))
        return Check(
            "ports",
            "Local ports",
            WARN,
            "Local ports: " + "; ".join(reasons) + ".",
            "No change is needed unless setup cannot start the local AI. Close "
            "the other program or choose “Check again”.",
        )
    return Check(
        "ports",
        "Local ports",
        PASS,
        f"Local model ports are available ({', '.join(str(port) for port in model_ports)}).",
    )


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------
def run(
    app_root: Path,
    workspace: Path,
    *,
    downloads_dir: Optional[Path] = None,
    models_dir: Optional[Path] = None,
    runtime_dir: Optional[Path] = None,
    required_bytes: int = REQUIRED_FREE_BYTES,
    model_ports: Sequence[int] = MODEL_PORTS,
    tls_urls: Sequence[str] = TLS_URLS,
    tls_timeout: float = TLS_TIMEOUT,
    network: bool = True,
    model_label: str = "Qwen2.5-Coder 0.5B",
) -> PreflightReport:
    """Run every check and return a copyable, structured report."""
    root = Path(app_root)
    work = Path(workspace)

    def safe(key: str, label: str, function: Callable[[], Check]) -> Check:
        try:
            return function()
        except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
            return Check(
                key,
                label,
                FAIL,
                f"this check could not run: {type(exc).__name__}: {_redact_text(str(exc))}",
                "Restart OffGrid and try again. If it repeats, copy the report "
                "and include it with your support message.",
            )

    checks: List[Check] = [
        safe("architecture", "Operating system and CPU", check_architecture),
        safe(
            "disk",
            "Disk space",
            lambda: check_disk(
                root,
                downloads_dir=downloads_dir,
                models_dir=models_dir,
                runtime_dir=runtime_dir,
                required_bytes=required_bytes,
            ),
        ),
        safe(
            "folders",
            "Writable folders",
            lambda: check_writable(
                root,
                work,
                downloads_dir=downloads_dir,
                models_dir=models_dir,
                runtime_dir=runtime_dir,
            ),
        ),
        safe("quarantine", "Quarantine and download markings", lambda: check_quarantine(root)),
        safe("proxy", "Proxy settings", check_proxy),
    ]
    if network:
        checks.append(
            safe(
                "tls",
                "HTTPS and certificates",
                lambda: check_tls(tls_urls, timeout=tls_timeout),
            )
        )
    else:
        checks.append(
            Check(
                "tls",
                "HTTPS and certificates",
                SKIP,
                "Skipped because OffGrid is in offline mode.",
            )
        )
    checks.append(
        safe(
            "ports",
            "Local ports",
            lambda: check_ports(model_ports=model_ports),
        )
    )

    context = {
        "version": __version__,
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
        "app_folder": str(root),
        "workspace": str(work),
        "model": model_label,
    }
    return PreflightReport(tuple(checks), _now(), context)
