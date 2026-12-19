#!/usr/bin/env python3
"""Read-only self-test for the OffGrid Termux phone hub.

The report checks the things that usually break a phone hub: key and state
permissions, the listening port and health endpoint, the battery source and
guard policy, wake lock, notifications, boot hook, watchpet job, model server,
fleet peers, and the local voice helper.

It is safe to share: it never writes files or state, never stops or starts a
service, never sends a notification, and never prints keys, tokens, cookies or
chat text.  Run with ``--json`` for a machine-readable report.  Exit status is
0 when no check failed (warnings are allowed), 1 when a check failed, and 2 for
invalid command-line arguments.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import socket
import ssl
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = SCRIPT_DIR.parent
if str(DEFAULT_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_ROOT))

from offgrid.lan_http import is_lan_url, pinned_http_opener, resolve_lan_url  # noqa: E402
from offgrid.path_safety import is_link_like  # noqa: E402

DEFAULT_PORT = 8099
DEFAULT_VOICE_PORT = 8100
DEFAULT_MODEL_PORT = 8089
DEFAULT_TIMEOUT = 2.0
MAX_DETAIL_CHARS = 600
MAX_RESPONSE_BYTES = 1024 * 1024
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
REPORT_SCHEMA = "offgrid.termux_selftest.v1"
STATUS_RANK = {"skip": 0, "pass": 1, "warn": 2, "fail": 3}
_BATTERY_MODULE: Any = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect from a local or LAN check."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _request_scheme(environ: Mapping[str, str]) -> str:
    """Resolve the hub URL scheme the same way termux_hub.sh does.

    Explicit ``--scheme`` wins in the caller.  Otherwise a set
    ``OFFGRID_HUB_HTTPS`` (truthy or false) overrides the saved state file,
    matching the shell script.  The saved ``hub-https`` marker is used only
    when the environment variable is absent; symlinks and bad values mean HTTP.
    """
    if "OFFGRID_HUB_HTTPS" in environ:
        raw = str(environ.get("OFFGRID_HUB_HTTPS") or "").strip().lower()
        return "https" if raw in ("1", "true", "yes", "on") else "http"
    return "auto"


def _saved_hub_scheme(state_dir: Path) -> str:
    marker = state_dir / "hub-https"
    try:
        if is_link_like(marker) or not marker.is_file():
            return "http"
        first = marker.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, IndexError):
        return "http"
    if first and first[0].strip() == "1":
        return "https"
    return "http"


def _resolve_scheme(
    scheme: str, environ: Mapping[str, str], state_dir: Path
) -> str:
    requested = str(scheme or "auto").strip().lower()
    if requested not in ("auto", "http", "https"):
        raise ValueError("scheme must be auto, http or https")
    if requested != "auto":
        return requested
    from_env = _request_scheme(environ)
    if from_env != "auto":
        return from_env
    return _saved_hub_scheme(state_dir)


def _http_get(
    url: str, timeout: float, headers: Optional[Mapping[str, str]] = None
) -> Tuple[int, bytes]:
    """GET a local or LAN URL with proxies and redirects disabled.

    For the hub's loopback HTTPS endpoint only, the local self-signed
    certificate is accepted without verification because the phone's Studio
    creates it locally and the browser shows its fingerprint.  Every other
    HTTPS URL, including LAN peers, keeps normal certificate verification.
    """
    request = urllib.request.Request(
        url, headers=dict(headers or {}), method="GET"
    )
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        parsed = None
    if parsed is not None and parsed.scheme == "https" and parsed.hostname == "127.0.0.1":
        handlers: List[Any] = [urllib.request.ProxyHandler({}), _NoRedirect()]
        handlers.append(
            urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
        )
        opener = urllib.request.build_opener(*handlers)
    else:
        target = resolve_lan_url(url)
        if target is None:
            raise ValueError("URL does not resolve to a private local network address")
        opener = pinned_http_opener(target)
    with opener.open(request, timeout=timeout) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("response was too large")
        return int(response.status), body


def _status_worst(statuses: Sequence[str]) -> str:
    return max(statuses, key=lambda item: STATUS_RANK.get(item, 0))


def _resolve_from_root(value: str, root: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(root) / path
    return path


def _is_lan_url(url: str) -> bool:
    """Use the shared fleet rule: loopback, private ranges, and .local only."""
    return is_lan_url(url)


def _load_battery_module() -> Any:
    """Load the battery helper beside this script without writing bytecode."""
    global _BATTERY_MODULE
    if _BATTERY_MODULE is not None:
        return _BATTERY_MODULE
    path = SCRIPT_DIR / "termux_battery.py"
    if not path.is_file():
        return None
    name = "offgrid_termux_battery_selftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    _BATTERY_MODULE = module
    return module


def _valid_port(value: Any) -> bool:
    return isinstance(value, int) and 1 <= value <= 65535


def _short(value: Any, limit: int = MAX_DETAIL_CHARS) -> str:
    text = " ".join(str(value).split())
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _mode_text(path: Path) -> str:
    try:
        return "%03o" % stat.S_IMODE(path.lstat().st_mode)
    except OSError:
        return "?"


class SelfTest:
    """Run read-only checks against one Termux hub installation."""

    def __init__(
        self,
        root: Path,
        *,
        home: Optional[Path] = None,
        state_dir: Optional[Path] = None,
        port: int = DEFAULT_PORT,
        voice_port: int = DEFAULT_VOICE_PORT,
        model_port: int = DEFAULT_MODEL_PORT,
        timeout: float = DEFAULT_TIMEOUT,
        scheme: str = "auto",
        environ: Optional[Mapping[str, str]] = None,
        battery: Any = None,
        which: Optional[Callable[[str], Optional[str]]] = None,
        socket_connect: Optional[Callable[..., Any]] = None,
        open_url: Optional[Callable[..., Tuple[int, bytes]]] = None,
        termux: Optional[bool] = None,
    ) -> None:
        self.environ = dict(os.environ if environ is None else environ)
        self.root = Path(root).expanduser()
        if home is not None:
            self.home = Path(home).expanduser()
        else:
            configured_home = self.environ.get("HOME", "").strip()
            self.home = (
                Path(configured_home).expanduser()
                if configured_home
                else Path.home()
            )
        if state_dir is not None:
            self.state_dir = Path(state_dir).expanduser()
        else:
            configured_state = self.environ.get(
                "OFFGRID_HUB_STATE_DIR", ""
            ).strip()
            if configured_state:
                self.state_dir = _resolve_from_root(configured_state, self.root)
            else:
                self.state_dir = self.home / ".offgrid" / "termux-hub"
        configured_key = self.environ.get("OFFGRID_HUB_KEY_FILE", "").strip()
        if configured_key:
            self.key_file = _resolve_from_root(configured_key, self.root)
        else:
            self.key_file = self.state_dir / "studio-key"
        self.port = int(port)
        self.voice_port = int(voice_port)
        self.model_port = int(model_port)
        self.timeout = float(timeout)
        self.scheme = _resolve_scheme(scheme, self.environ, self.state_dir)
        self.which = which or shutil.which
        self.socket_connect = socket_connect or socket.create_connection
        self.open_url = open_url or _http_get
        if termux is None:
            prefix = self.environ.get("PREFIX", "")
            termux = bool(
                self.environ.get("TERMUX_VERSION", "").strip()
                or "com.termux" in prefix
            )
        self.termux = bool(termux)
        self.battery = battery if battery is not None else _load_battery_module()
        self.secrets = self._collect_secrets()

    # -- secret handling -------------------------------------------------
    def _collect_secrets(self) -> List[str]:
        values = set()

        def add(value: Any) -> None:
            text = str(value or "").strip()
            if len(text) >= 4:
                values.add(text)
                for line in text.splitlines():
                    line = line.strip()
                    if len(line) >= 4:
                        values.add(line)

        secret_names = {
            "OFFGRID_STUDIO_KEY",
            "OFFGRID_HUB_ACCESS_KEY",
            "OFFGRID_HUB_SESSION",
            "OFFGRID_HUB_TOKEN",
            "OFFGRID_FLEET_TOKEN",
            "OFFGRID_VOICE_TOKEN",
            "OFFGRID_API_KEY",
            "OFFGRID_PAIRING_CODE",
            "OFFGRID_BACKUP_PASSWORD",
            "OFFGRID_SESSION_TOKEN",
        }
        for name, value in self.environ.items():
            upper = name.upper()
            if upper in secret_names:
                add(value)
            elif any(
                word in upper
                for word in ("TOKEN", "SECRET", "PASSWORD", "PASSPHRASE", "API_KEY")
            ) and not upper.endswith(("_FILE", "_DIR", "_PATH")):
                add(value)
        try:
            if (
                not is_link_like(self.key_file)
                and self.key_file.is_file()
                and self.key_file.stat().st_size <= 8192
            ):
                add(self.key_file.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
        registry = self.root / ".offgrid" / "fleet.json"
        try:
            if registry.is_file() and registry.stat().st_size <= MAX_RESPONSE_BYTES:
                data = json.loads(registry.read_text(encoding="utf-8", errors="replace"))
                entries = data.get("peers") if isinstance(data, dict) else None
                if isinstance(entries, list):
                    for peer in entries:
                        if isinstance(peer, dict):
                            add(peer.get("token"))
        except (OSError, ValueError):
            pass
        return sorted(values, key=len, reverse=True)

    def redact(self, value: Any) -> str:
        text = str(value)
        for secret in self.secrets:
            if secret:
                text = text.replace(secret, "[redacted]")
        text = re.sub(
            r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[redacted]", text
        )
        text = re.sub(
            r"(?i)((?:token|access_key|api_key|key|password|passphrase)=)[^&\s]+",
            r"\1[redacted]",
            text,
        )
        return text

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, list):
            return [self._redact_value(item) for item in value]
        if isinstance(value, dict):
            return {key: self._redact_value(item) for key, item in value.items()}
        return value

    # -- report ----------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        checks: List[Dict[str, str]] = []
        for ident, title, method in (
            ("studio_key", "Studio key and state permissions", self._check_studio_key),
            ("port", "Hub port listening", self._check_port),
            ("health", "Hub health endpoint", self._check_health),
            ("battery_source", "Battery source and guard policy", self._check_battery),
            ("wake_lock", "Termux wake lock", self._check_wake_lock),
            ("notifications", "Termux notifications", self._check_notifications),
            ("boot_hook", "Boot hook", self._check_boot_hook),
            ("watchpet", "Watchpet job", self._check_watchpet),
            ("model_load", "Model load", self._check_model),
            ("peer", "Fleet peer", self._check_peer),
            ("voice_helper", "Local voice helper", self._check_voice),
        ):
            try:
                status, detail = method()
            except Exception as exc:  # noqa: BLE001 - one check must not hide the rest
                status = "fail"
                detail = "check failed: %s: %s" % (type(exc).__name__, exc)
            detail = _short(self.redact(detail))
            checks.append(
                {
                    "id": ident,
                    "title": title,
                    "status": status,
                    "detail": detail,
                }
            )
        counts = {
            "pass": sum(1 for item in checks if item["status"] == "pass"),
            "warn": sum(1 for item in checks if item["status"] == "warn"),
            "fail": sum(1 for item in checks if item["status"] == "fail"),
            "skip": sum(1 for item in checks if item["status"] == "skip"),
        }
        if counts["fail"]:
            overall = "fail"
        elif counts["warn"]:
            overall = "warn"
        else:
            overall = "ok"
        report = {
            "schema": REPORT_SCHEMA,
            "read_only": True,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "root": str(self.root),
            "hub_port": self.port,
            "hub_scheme": self.scheme,
            "voice_port": self.voice_port,
            "model_port": self.model_port,
            "overall": overall,
            "counts": counts,
            "checks": checks,
        }
        return self._redact_value(report)

    @staticmethod
    def render_human(report: Mapping[str, Any]) -> str:
        lines = [
            "OffGrid phone self-test (read-only)",
            "Root: %s" % report["root"],
            "Hub: %s://127.0.0.1:%d/  Voice: http://127.0.0.1:%d/"
            % (
                report.get("hub_scheme", "http"),
                report["hub_port"],
                report["voice_port"],
            ),
            "",
        ]
        for check in report["checks"]:
            lines.append(
                "%-4s %s: %s"
                % (
                    str(check["status"]).upper(),
                    check["id"],
                    check["detail"],
                )
            )
        counts = report["counts"]
        lines.extend(
            [
                "",
                "Summary: %d pass, %d warn, %d fail, %d skip"
                % (counts["pass"], counts["warn"], counts["fail"], counts["skip"]),
                "Overall: %s" % str(report["overall"]).upper(),
                "No files were changed by this check.",
                "This report contains no keys, tokens, cookies or chat text.",
            ]
        )
        return "\n".join(lines)

    # -- checks ----------------------------------------------------------
    def _check_studio_key(self) -> Tuple[str, str]:
        parts: List[Tuple[str, str]] = []
        state = self.state_dir
        if is_link_like(state):
            parts.append(("fail", "state directory is a symlink: %s" % state))
        elif not state.exists():
            parts.append(("warn", "state directory does not exist yet: %s" % state))
        elif not state.is_dir():
            parts.append(("fail", "state path is not a directory: %s" % state))
        else:
            mode = stat.S_IMODE(state.lstat().st_mode)
            if os.name == "posix" and (mode & 0o077):
                parts.append(
                    (
                        "fail",
                        "state directory mode is %s; expected 700: %s"
                        % (_mode_text(state), state),
                    )
                )
            else:
                suffix = " (mode %s)" % _mode_text(state) if os.name == "posix" else ""
                parts.append(("pass", "state directory is private%s: %s" % (suffix, state)))

        key = self.key_file
        if is_link_like(key):
            parts.append(("fail", "Studio key file is a symlink: %s" % key))
        elif not key.exists():
            parts.append(("warn", "Studio key file does not exist yet: %s" % key))
        elif not key.is_file():
            parts.append(("fail", "Studio key path is not a regular file: %s" % key))
        else:
            mode = stat.S_IMODE(key.lstat().st_mode)
            if os.name == "posix" and (mode & 0o077):
                parts.append(
                    (
                        "fail",
                        "Studio key mode is %s; expected 600: %s"
                        % (_mode_text(key), key),
                    )
                )
            else:
                suffix = "mode %s" % _mode_text(key) if os.name == "posix" else "mode checked on POSIX only"
                parts.append(("pass", "Studio key is present and private (%s): %s" % (suffix, key)))
        status = _status_worst([item[0] for item in parts])
        return status, "; ".join(item[1] for item in parts)

    def _check_port(self) -> Tuple[str, str]:
        if not _valid_port(self.port):
            return "fail", "invalid hub port: %r" % self.port
        target = ("127.0.0.1", self.port)
        try:
            connection = self.socket_connect(target, timeout=self.timeout)
        except ConnectionRefusedError:
            return "fail", "hub is not listening on 127.0.0.1:%d (not running)" % self.port
        except (socket.timeout, TimeoutError):
            return "fail", "hub is not listening or not answering on 127.0.0.1:%d (timed out)" % self.port
        except OSError as exc:
            return "fail", "cannot connect to 127.0.0.1:%d: %s" % (self.port, exc)
        try:
            if hasattr(connection, "close"):
                connection.close()
        except OSError:
            pass
        return "pass", "listening on 127.0.0.1:%d" % self.port

    def _check_health(self) -> Tuple[str, str]:
        if not _valid_port(self.port):
            return "fail", "invalid hub port: %r" % self.port
        scheme = self.scheme
        url = "%s://127.0.0.1:%d/health" % (scheme, self.port)
        try:
            status, body = self.open_url(url, self.timeout, {})
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return "fail", "health returned HTTP %s over %s" % (code, scheme)
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
            if scheme == "https":
                return (
                    "fail",
                    "health did not answer over https on 127.0.0.1:%d"
                    % self.port,
                )
            return "fail", "health did not answer on 127.0.0.1:%d" % self.port
        except ValueError as exc:
            return "fail", "health request failed: %s" % exc
        if status != 200:
            return "fail", "health returned HTTP %s over %s" % (status, scheme)
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except ValueError:
            return "fail", "health response was not JSON"
        if not isinstance(data, dict) or data.get("status") != "ok":
            return "fail", "health response did not report status ok"
        app = str(data.get("app") or "Unknown app")[:80]
        if scheme == "https":
            return (
                "pass",
                "health reports ok (%s) over https on 127.0.0.1:%d "
                "(local self-signed certificate)" % (app, self.port),
            )
        return "pass", "health reports ok (%s) over http on 127.0.0.1:%d" % (app, self.port)

    def _pause_marker(self) -> str:
        marker = self.state_dir / "battery-pause"
        try:
            if is_link_like(marker) or not marker.is_file():
                return ""
            return marker.read_text(encoding="utf-8", errors="replace").strip()[:500]
        except OSError:
            return ""

    def _check_battery(self) -> Tuple[str, str]:
        module = self.battery
        if module is None:
            return "fail", "battery helper is missing: %s" % (SCRIPT_DIR / "termux_battery.py")
        policy = None
        try:
            policy = module.policy_from_env(self.environ)
        except Exception as exc:  # noqa: BLE001 - PolicyError and bad env
            return "fail", "battery policy is invalid: %s" % exc
        try:
            sample = module.sample_battery()
        except Exception as exc:  # noqa: BLE001
            return "fail", "battery read failed: %s" % exc
        fallback = getattr(sample, "fallback_reason", "") if sample is not None else ""
        marker = self._pause_marker()
        if sample is None:
            if not self.termux:
                return "skip", "no battery source on this device (not running in Termux)"
            if not policy.enabled:
                return "warn", "battery guard is disabled and no battery reading is available"
            return "fail", "no readable battery; install Termux:API or expose power_supply"
        reading = sample.reading
        temperature = (
            "invalid"
            if getattr(reading, "temperature_invalid", False)
            else (
                "not exposed"
                if reading.temperature is None
                else "%.1f C" % reading.temperature
            )
        )
        detail = "source=%s; battery=%d%%; temperature=%s" % (
            sample.source,
            reading.percentage,
            temperature,
        )
        policy_text = module.policy_summary(policy)
        if not policy.enabled:
            detail += "; guard disabled; policy: " + policy_text
            if fallback:
                detail += "; termux-api fallback: " + fallback
            return "pass", detail
        try:
            decision = module.evaluate(reading, policy, bool(marker) or False)
        except Exception as exc:  # noqa: BLE001
            return "fail", "guard decision failed: %s" % exc
        detail += "; policy: %s; guard decision: %s" % (
            policy_text,
            "ALLOW" if decision.safe else "WOULD PAUSE",
        )
        if marker:
            detail += "; pause marker active"
        if fallback:
            detail += "; termux-api fallback: " + fallback
        if not decision.safe:
            detail += "; reason: " + (decision.reason or "guard would pause")
            return "warn", detail
        if decision.notice:
            detail += "; notice: " + decision.notice
        return "pass", detail

    def _check_wake_lock(self) -> Tuple[str, str]:
        if not self.termux:
            return "skip", "not running in Termux; no Android wake lock to check"
        if not self.which("termux-wake-lock"):
            return "fail", "termux-wake-lock is missing from this Termux install"
        marker = self.state_dir / "wakelock"
        if is_link_like(marker):
            return "fail", "wake lock marker is a symlink: %s" % marker
        if marker.is_file():
            return "pass", "termux-wake-lock is available and the hub recorded an active wake lock"
        return "warn", "termux-wake-lock is available, but the hub has no recorded wake lock (stopped or paused?)"

    def _check_notifications(self) -> Tuple[str, str]:
        if not self.termux:
            return "skip", "not running in Termux; no Android notifications to check"
        if self.which("termux-notification"):
            return "pass", "termux-notification is available (no test notification was sent)"
        return "warn", "termux-notification is missing; install Termux:API for alerts and unplug reminders"

    def _check_boot_hook(self) -> Tuple[str, str]:
        path = self.home / ".termux" / "boot" / "offgrid-hub"
        if not path.exists() and not is_link_like(path):
            return "warn", "boot hook is not installed (optional): %s" % path
        if is_link_like(path):
            return "warn", "boot hook is a symlink; expected a regular file: %s" % path
        if not path.is_file():
            return "warn", "boot hook is not a regular file: %s" % path
        if os.name == "posix" and not os.access(path, os.X_OK):
            return "warn", "boot hook is not executable; run chmod 700 %s" % path
        return "pass", "boot hook is installed and executable: %s" % path

    def _check_watchpet(self) -> Tuple[str, str]:
        wrapper = self.state_dir / "watchpet-job.sh"
        job = self.state_dir / "watchpet-job"
        last = self.state_dir / "watchpet-last"
        for path in (wrapper, job, last):
            if is_link_like(path):
                return "warn", "watchpet file is a symlink: %s" % path
        if wrapper.is_file() and job.is_file():
            detail = "watchpet job is installed (%s, %s)" % (job, wrapper)
            if os.name == "posix" and not os.access(wrapper, os.X_OK):
                detail += "; wrapper is not executable"
                return "warn", detail
            if last.is_file():
                try:
                    if last.stat().st_size <= 4096:
                        values = {}
                        for line in last.read_text(
                            encoding="utf-8", errors="replace"
                        ).splitlines():
                            key, sep, value = line.partition("=")
                            if sep and key in ("status", "checked", "port"):
                                values[key] = value.strip()[:80]
                        if values:
                            detail += "; last check: " + ", ".join(
                                "%s=%s" % (key, values[key])
                                for key in ("status", "checked", "port")
                                if key in values
                            )
                except OSError:
                    pass
            else:
                detail += "; no check recorded yet"
            return "pass", detail
        if wrapper.exists() or job.exists():
            return "warn", "watchpet job is only partly installed; reinstall with: sh scripts/termux_watchpet.sh --install"
        return "warn", "watchpet job is not installed (optional); run: sh scripts/termux_watchpet.sh --install"

    def _check_model(self) -> Tuple[str, str]:
        model_dir = self.root / "models"
        models: List[Path] = []
        try:
            if model_dir.is_dir():
                models = sorted(
                    path
                    for path in model_dir.glob("*.gguf")
                    if path.is_file()
                )
        except OSError:
            models = []
        loaded = 0
        reason = ""
        if _valid_port(self.model_port):
            url = "http://127.0.0.1:%d/v1/models" % self.model_port
            try:
                status, body = self.open_url(url, self.timeout, {})
                if status == 200:
                    data = json.loads(body.decode("utf-8", errors="replace"))
                    items = data.get("data") if isinstance(data, dict) else None
                    if isinstance(items, list):
                        loaded = len(items)
                else:
                    reason = "HTTP %s" % status
            except urllib.error.HTTPError as exc:
                reason = "HTTP %s" % exc.code
                exc.close()
            except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
                reason = "no response"
            except ValueError:
                reason = "invalid response"
        else:
            reason = "invalid model port"
        if loaded:
            return "pass", "model server loaded %d model(s) on 127.0.0.1:%d" % (
                loaded,
                self.model_port,
            )
        if models:
            return "warn", "%d GGUF model file(s) in models/; model server on 127.0.0.1:%d is not answering (%s)" % (
                len(models),
                self.model_port,
                reason or "no response",
            )
        if self._configured_peers():
            return "warn", "no local GGUF model; fleet peers are configured (model may run on a peer)"
        return "fail", "no GGUF model in %s and model server on 127.0.0.1:%d is not answering (%s)" % (
            model_dir,
            self.model_port,
            reason or "no response",
        )

    def _fleet_registry(self) -> Tuple[Optional[List[Dict[str, Any]]], str]:
        path = self.root / ".offgrid" / "fleet.json"
        if not path.exists():
            return None, "no fleet peer registry yet: %s (optional)" % path
        try:
            if is_link_like(path) or not path.is_file():
                return [], "fleet peer registry is not a regular file: %s" % path
            if path.stat().st_size > MAX_RESPONSE_BYTES:
                return [], "fleet peer registry is too large: %s" % path
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            return [], "fleet peer registry is not valid JSON: %s (%s)" % (path, exc)
        entries = data.get("peers") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return [], "fleet peer registry has no peer list: %s" % path
        return [item for item in entries if isinstance(item, dict)], ""

    def _configured_peers(self) -> List[Dict[str, Any]]:
        peers, _ = self._fleet_registry()
        return peers or []

    def _check_peer(self) -> Tuple[str, str]:
        peers, error = self._fleet_registry()
        if error and peers is None:
            return "skip", error
        if error:
            return "fail", error
        if not peers:
            return "skip", "no fleet peers configured (optional)"
        awake = 0
        notes: List[str] = []
        for peer in peers[:10]:
            name = _short(peer.get("name") or "peer", 60)
            url = str(peer.get("url") or "").strip().rstrip("/")
            if not _is_lan_url(url):
                notes.append("%s: skipped non-LAN or invalid URL" % name)
                continue
            token = str(peer.get("token") or "")
            headers = {"Authorization": "Bearer " + token} if token else {}
            try:
                status, body = self.open_url(
                    url + "/fleet/info", self.timeout, headers
                )
                if status != 200:
                    notes.append("%s: HTTP %s" % (name, status))
                    continue
                data = json.loads(body.decode("utf-8", errors="replace"))
                if not isinstance(data, dict):
                    notes.append("%s: invalid reply" % name)
                    continue
                models = data.get("models")
                if isinstance(models, list) and models:
                    awake += 1
                    notes.append("%s: answers with %d model(s)" % (name, len(models)))
                else:
                    notes.append("%s: answers without a model" % name)
            except urllib.error.HTTPError as exc:
                code = exc.code
                exc.close()
                if code in (401, 403):
                    notes.append("%s: token refused (HTTP %s)" % (name, code))
                else:
                    notes.append("%s: HTTP %s" % (name, code))
            except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
                notes.append("%s: unreachable" % name)
            except ValueError:
                notes.append("%s: invalid reply" % name)
        detail = "%d of %d peer(s) answered with a model: %s" % (
            awake,
            len(peers),
            "; ".join(notes[:6]),
        )
        if awake:
            return "pass", detail
        return "warn", "no peer answered with a model; " + detail

    def _check_voice(self) -> Tuple[str, str]:
        if not _valid_port(self.voice_port):
            return "fail", "invalid voice port: %r" % self.voice_port
        url = "http://127.0.0.1:%d/health" % self.voice_port
        try:
            status, body = self.open_url(url, self.timeout, {})
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return "warn", "voice helper answered HTTP %s" % code
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError):
            return "skip", "voice helper is not running on 127.0.0.1:%d (optional)" % self.voice_port
        except ValueError as exc:
            return "fail", "voice health request failed: %s" % exc
        if status != 200:
            return "warn", "voice helper answered HTTP %s" % status
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except ValueError:
            return "fail", "voice helper health response was not JSON"
        if not isinstance(data, dict):
            return "fail", "voice helper health response was not a JSON object"
        if data.get("ok") is not True:
            detail = str(data.get("detail") or "health reported not ready")
            return "warn", "voice helper is running but not ready: %s" % detail
        backend = _short(data.get("backend") or "unknown", 40)
        tts = data.get("tts")
        if isinstance(tts, dict):
            tts_backend = _short(tts.get("backend") or "unknown", 40)
            if tts.get("ok") is False:
                reason = _short(tts.get("detail") or "not configured", 160)
                return "warn", "voice helper answers on 127.0.0.1:%d (backend=%s), but local reply speech is not ready: %s" % (
                    self.voice_port,
                    backend,
                    reason,
                )
            return "pass", "local voice helper answers on 127.0.0.1:%d; speech backend=%s; reply speech=%s" % (
                self.voice_port,
                backend,
                tts_backend,
            )
        return "pass", "local voice helper answers on 127.0.0.1:%d; speech backend=%s" % (
            self.voice_port,
            backend,
        )


def _env_port(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _parser(default_port: int, default_voice_port: int) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only OffGrid phone hub self-test. Prints a shareable report "
            "with no keys, tokens, cookies or chat text."
        )
    )
    parser.add_argument(
        "--root",
        default=str(DEFAULT_ROOT),
        help="OffGrid folder to inspect (default: folder that contains this script)",
    )
    parser.add_argument(
        "--home",
        default="",
        help="home folder to inspect (default: $HOME)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=default_port,
        help="Studio hub port on 127.0.0.1 (default: %d)" % DEFAULT_PORT,
    )
    parser.add_argument(
        "--voice-port",
        type=int,
        default=default_voice_port,
        help="local voice helper port on 127.0.0.1 (default: %d)"
        % DEFAULT_VOICE_PORT,
    )
    parser.add_argument(
        "--model-port",
        type=int,
        default=_env_port("OFFGRID_PORT", DEFAULT_MODEL_PORT),
        help="managed llama-server port on 127.0.0.1 (default: %d)"
        % DEFAULT_MODEL_PORT,
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="seconds to wait for each local or peer check (default: %s)"
        % DEFAULT_TIMEOUT,
    )
    parser.add_argument(
        "--scheme",
        choices=("auto", "http", "https"),
        default="auto",
        help=(
            "hub URL scheme: auto (default: OFFGRID_HUB_HTTPS, then saved "
            "hub-https state), http, or https"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a machine-readable JSON report instead of text",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser(
        _env_port("OFFGRID_HUB_PORT", DEFAULT_PORT),
        _env_port("OFFGRID_VOICE_PORT", DEFAULT_VOICE_PORT),
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    root = Path(args.root).expanduser()
    if not root.is_dir():
        print(
            "OffGrid self-test: --root is not a directory: %s" % root,
            file=sys.stderr,
        )
        return EXIT_USAGE
    for label, value in (
        ("--port", args.port),
        ("--voice-port", args.voice_port),
        ("--model-port", args.model_port),
    ):
        if not _valid_port(value):
            print(
                "OffGrid self-test: %s must be between 1 and 65535" % label,
                file=sys.stderr,
            )
            return EXIT_USAGE
    if not math.isfinite(args.timeout) or args.timeout <= 0 or args.timeout > 120:
        print(
            "OffGrid self-test: --timeout must be a positive number up to 120 seconds",
            file=sys.stderr,
        )
        return EXIT_USAGE
    home = Path(args.home).expanduser() if args.home else None
    selftest = SelfTest(
        root,
        home=home,
        port=args.port,
        voice_port=args.voice_port,
        model_port=args.model_port,
        timeout=args.timeout,
        scheme=args.scheme,
    )
    report = selftest.run()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(selftest.render_human(report))
    return EXIT_FAILED if report["overall"] == "fail" else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
