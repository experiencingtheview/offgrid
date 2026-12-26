"""Offline release mirror health, self-repair, and notifications.

This is the server-side companion to the pinned Python tree-digest gate.  It
never downloads anything: a hardware server keeps the six pinned archives and
the release files on local disk, and this module verifies them, repairs the
digest table when the archives are trustworthy, and turns every finding into a
notification.

Only deterministic repairs are attempted.  A missing or corrupt archive, a
read-only table, a full disk, or a non-POSIX host is flagged for a human; the
guard does not invent bytes or hide a broken mirror.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Set
from urllib.parse import urlsplit

from . import hardware, release
from .http_servers import OffGridHTTPServer
from .python_tree_digests import (
    PLATFORM_ORDER,
    TABLE_NAME,
    PinnedArchive,
    ReproError,
    compare_table,
    compute_digests,
    parse_table,
    read_pins,
    verify_local_archive,
    write_table,
)

SCHEMA = "offgrid.release-guard/1"
DEFAULT_MIN_FREE_GB = 2.0
NOTIFICATIONS_NAME = "notifications.jsonl"
STATE_NAME = "active-notifications.json"
ARTIFACT_NAMES = (
    "offgrid-portable.zip",
    "SHA256SUMS",
    "offgrid-release.json",
    "offgrid-release.json.sig",
)


class GuardError(RuntimeError):
    """The local mirror could not be inspected or its state could not be kept."""


@dataclass(frozen=True)
class Notification:
    """One user-facing finding or automatic repair."""

    timestamp: float
    level: str
    code: str
    message: str
    fix: str = ""
    needs_human: bool = False

    @property
    def key(self) -> str:
        return f"{self.code}:{self.message}"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "fix": self.fix,
            "needs_human": self.needs_human,
        }


@dataclass
class Check:
    """One deterministic guard check."""

    name: str
    ok: bool
    detail: str
    fix: str = ""
    fixed: bool = False
    needs_human: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "fix": self.fix,
            "fixed": self.fixed,
            "needs_human": self.needs_human,
        }


@dataclass
class GuardReport:
    """The result of one offline mirror pass."""

    timestamp: float
    checks: List[Check] = field(default_factory=list)
    notifications: List[Notification] = field(default_factory=list)
    error: str = ""

    @property
    def healthy(self) -> bool:
        return (
            not self.error
            and all(check.ok for check in self.checks)
            and not self.needs_human
        )

    @property
    def fixed(self) -> List[str]:
        return [check.name for check in self.checks if check.fixed]

    @property
    def needs_human(self) -> List[str]:
        return [check.name for check in self.checks if check.needs_human]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA,
            "timestamp": self.timestamp,
            "healthy": self.healthy,
            "fixed": self.fixed,
            "needs_human": self.needs_human,
            "checks": [check.as_dict() for check in self.checks],
            "notifications": [
                notification.as_dict() for notification in self.notifications
            ],
            "error": self.error,
        }

    def as_text(self) -> str:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.timestamp))
        lines = [
            "OffGrid offline release guard",
            f"Generated: {stamp}",
            f"Result: {'HEALTHY' if self.healthy else 'ATTENTION NEEDED'}",
        ]
        for check in self.checks:
            if check.fixed:
                label = "FIXED"
            elif check.ok:
                label = "ok"
            elif check.needs_human:
                label = "FAIL"
            else:
                label = "warn"
            lines.append(f"[{label}] {check.name}: {check.detail}")
            if check.fix and not check.ok:
                lines.append(f"       fix: {check.fix}")
        if self.notifications:
            lines.append("")
            lines.append("Notifications:")
            for notification in self.notifications:
                lines.append(
                    f"[{notification.level}] {notification.message}"
                )
                if notification.fix:
                    lines.append(f"       {notification.fix}")
        if self.error:
            lines.append(f"error: {self.error}")
        if self.fixed:
            lines.append("")
            lines.append("Automatically repaired: " + ", ".join(self.fixed))
        if self.needs_human:
            lines.append("Needs a human: " + ", ".join(self.needs_human))
        return "\n".join(lines)


class ReleaseGuard:
    """Inspect and safely repair a local release mirror."""

    def __init__(
        self,
        repo: Path,
        archives: Path,
        *,
        table: Optional[Path] = None,
        artifacts: Optional[Path] = None,
        pins: Optional[Mapping[str, PinnedArchive]] = None,
        min_free_gb: float = DEFAULT_MIN_FREE_GB,
        fix: bool = True,
    ) -> None:
        self.repo = Path(repo).resolve()
        self.archives = Path(archives).resolve()
        self.table = Path(table).resolve() if table is not None else self.repo / TABLE_NAME
        self.artifacts = Path(artifacts).resolve() if artifacts is not None else None
        self.pins = pins
        try:
            self.min_free_gb = max(0.0, float(min_free_gb))
        except (TypeError, ValueError):
            self.min_free_gb = DEFAULT_MIN_FREE_GB
        self.fix = bool(fix)

    def _add(
        self,
        report: GuardReport,
        check: Check,
    ) -> None:
        report.checks.append(check)
        if check.fixed:
            report.notifications.append(
                Notification(
                    timestamp=report.timestamp,
                    level="fixed",
                    code=check.name,
                    message=check.detail,
                    fix=check.fix,
                    needs_human=False,
                )
            )
        elif not check.ok:
            report.notifications.append(
                Notification(
                    timestamp=report.timestamp,
                    level="error" if check.needs_human else "warning",
                    code=check.name,
                    message=check.detail,
                    fix=check.fix,
                    needs_human=check.needs_human,
                )
            )

    def run(self) -> GuardReport:
        """Run one pass.  No network request is made."""
        report = GuardReport(timestamp=time.time())
        try:
            self._check_hardware(report)
            pins = dict(self.pins) if self.pins is not None else read_pins(self.repo)
            archives_ok = self._check_archives(report, pins)
            if archives_ok and os.name == "posix":
                self._check_table(report, pins)
            if self.artifacts is not None:
                self._check_artifacts(report)
        except Exception as exc:  # noqa: BLE001 - a guard pass must stay observable
            report.error = f"{type(exc).__name__}: {exc}"
            report.notifications.append(
                Notification(
                    timestamp=report.timestamp,
                    level="error",
                    code="guard",
                    message=f"the release guard could not finish: {exc}",
                    fix="inspect the server's paths and permissions, then run the guard again",
                    needs_human=True,
                )
            )
        return report

    def _check_hardware(self, report: GuardReport) -> None:
        try:
            measured = hardware.observe(str(self.repo))
        except Exception as exc:  # noqa: BLE001 - diagnostics are best effort
            measured = {}
            self._add(
                report,
                Check(
                    "hardware",
                    False,
                    f"hardware could not be measured: {exc}",
                    "check the server's Python platform and permissions",
                    needs_human=True,
                ),
            )
        else:
            accelerators = ", ".join(measured.get("accelerators") or ()) or "no accelerator"
            self._add(
                report,
                Check(
                    "hardware",
                    True,
                    (
                        f"{measured.get('os', 'unknown')} {measured.get('machine', 'unknown')}, "
                        f"{measured.get('cpu_count', '?')} cores, "
                        f"{measured.get('ram_gb', 0):g} GB RAM; {accelerators}"
                    ),
                ),
            )

        if os.name != "posix":
            self._add(
                report,
                Check(
                    "platform",
                    False,
                    "the tree digest needs POSIX tar executable bits",
                    "run this mirror on Linux or macOS, or use a POSIX helper host",
                    needs_human=True,
                ),
            )
            return
        self._add(
            report,
            Check("platform", True, "POSIX extraction preserves tar executable bits"),
        )
        free_gb = 0.0
        try:
            free_gb = float(hardware.disk_free_gb(str(self.archives)))
        except (TypeError, ValueError):
            free_gb = 0.0
        if free_gb <= 0:
            try:
                free_gb = float(measured.get("disk_free_gb") or 0.0)
            except (TypeError, ValueError):
                pass
        if free_gb < self.min_free_gb:
            self._add(
                report,
                Check(
                    "disk",
                    False,
                    f"{free_gb:.1f} GB free; need at least {self.min_free_gb:.1f} GB",
                    "free disk space or attach storage before the next mirror update",
                    needs_human=True,
                ),
            )
        else:
            self._add(report, Check("disk", True, f"{free_gb:.1f} GB free"))

    def _check_archives(
        self, report: GuardReport, pins: Mapping[str, PinnedArchive]
    ) -> bool:
        problems: List[str] = []
        for key in PLATFORM_ORDER:
            pin = pins.get(key)
            if pin is None:
                problems.append(f"{key}: no pin")
                continue
            path = self.archives / f"{key}.tar.gz"
            try:
                verify_local_archive(path, pin.sha256, key)
            except ReproError as exc:
                problems.append(str(exc))
        if problems:
            detail = "; ".join(problems)
            self._add(
                report,
                Check(
                    "archives",
                    False,
                    detail,
                    (
                        "copy the pinned archive into "
                        f"{self.archives}/<platform>.tar.gz and run the guard again"
                    ),
                    needs_human=True,
                ),
            )
            return False
        self._add(
            report,
            Check(
                "archives",
                True,
                f"{len(PLATFORM_ORDER)} pinned archives match their SHA-256 values",
            ),
        )
        return True

    def _check_table(
        self, report: GuardReport, pins: Mapping[str, PinnedArchive]
    ) -> None:
        path = self.table
        if path.is_symlink():
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    f"digest table is a symlink: {path}",
                    "replace the symlink with a regular file and run the guard again",
                    needs_human=True,
                ),
            )
            return
        existing = ""
        missing = not path.is_file()
        try:
            if not missing:
                existing = path.read_text(encoding="utf-8")
        except OSError as exc:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    f"could not read {path}: {exc}",
                    "fix the file permissions or ownership",
                    needs_human=True,
                ),
            )
            return

        try:
            digests = compute_digests(
                pins,
                archive_dir=self.archives,
                offline=True,
            )
        except ReproError as exc:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    f"could not compute the canonical digests: {exc}",
                    "check the archive extraction host and the local archives",
                    needs_human=True,
                ),
            )
            return

        try:
            shipped = parse_table(existing) if existing else {}
            errors = list(compare_table(digests, shipped))
            if missing:
                errors.insert(0, "the table is missing")
        except ReproError as exc:
            errors = [str(exc)]

        if not errors:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    True,
                    f"{len(digests)} entries match the pinned archives",
                ),
            )
            return

        detail = "; ".join(errors)
        if not self.fix:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    f"stale or incomplete: {detail}",
                    "run the guard with self-repair enabled",
                    needs_human=True,
                ),
            )
            return
        try:
            write_table(path, digests, existing)
            repaired_text = path.read_text(encoding="utf-8")
            repaired = parse_table(repaired_text)
            remaining = compare_table(digests, repaired)
        except (OSError, ReproError) as exc:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    f"could not repair {path}: {exc}",
                    "fix the table's permissions or replace it with a writable file",
                    needs_human=True,
                ),
            )
            return
        if remaining:
            self._add(
                report,
                Check(
                    "python-tree-digests",
                    False,
                    "repair did not converge: " + "; ".join(remaining),
                    "inspect the digest table and the local archives",
                    needs_human=True,
                ),
            )
            return
        self._add(
            report,
            Check(
                "python-tree-digests",
                True,
                f"repaired {len(digests)} canonical entries from local archives; was: {detail}",
                fixed=True,
            ),
        )

    def _check_artifacts(self, report: GuardReport) -> None:
        artifacts = self.artifacts
        if artifacts is None:
            return
        missing = [
            name
            for name in ARTIFACT_NAMES
            if not (artifacts / name).is_file() or (artifacts / name).is_symlink()
        ]
        if missing:
            self._add(
                report,
                Check(
                    "release-files",
                    False,
                    "missing " + ", ".join(missing) + f" in {artifacts}",
                    "copy the signed release files into the mirror directory",
                    needs_human=True,
                ),
            )
            return
        try:
            verified = release.verify_release(artifacts / "offgrid-portable.zip")
        except (release.ReleaseError, OSError) as exc:
            self._add(
                report,
                Check(
                    "release-files",
                    False,
                    f"release verification failed: {exc}",
                    "rebuild and re-sign the release, then replace all four files together",
                    needs_human=True,
                ),
            )
            return
        self._add(
            report,
            Check(
                "release-files",
                True,
                f"signed release {verified.tag} verified ({verified.artifact})",
            ),
        )


class NotificationStore:
    """Persist only new notifications so a server does not repeat itself."""

    def __init__(self, directory: Path, *, notifications: Optional[Path] = None) -> None:
        self.directory = Path(directory)
        self.notifications = (
            Path(notifications)
            if notifications is not None
            else self.directory / NOTIFICATIONS_NAME
        )
        self.state = self.directory / STATE_NAME
        self._lock = threading.Lock()

    def _active_keys(self) -> Set[str]:
        try:
            data = json.loads(self.state.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError) as exc:
            raise GuardError(f"could not read {self.state}: {exc}") from exc
        if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
            raise GuardError(f"invalid notification state in {self.state}")
        return set(data)

    def _write_atomic(self, path: Path, data: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(data, encoding="utf-8")
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def record(self, report: GuardReport) -> List[Notification]:
        """Append new events and return them; repeated findings stay quiet."""
        notifications = list(report.notifications)
        with self._lock:
            previous = self._active_keys()
            current = {item.key for item in notifications}
            new = [item for item in notifications if item.key not in previous]
            for key in sorted(previous - current):
                code, _separator, detail = key.partition(":")
                new.append(
                    Notification(
                        timestamp=report.timestamp,
                        level="resolved",
                        code="resolved",
                        message=f"resolved {code}: {detail}",
                        needs_human=False,
                    )
                )
            if new:
                self.notifications.parent.mkdir(parents=True, exist_ok=True)
                with self.notifications.open("a", encoding="utf-8") as handle:
                    for item in new:
                        handle.write(
                            json.dumps(item.as_dict(), ensure_ascii=True, sort_keys=True)
                            + "\n"
                        )
            self._write_atomic(
                self.state,
                json.dumps(sorted(current), indent=2, ensure_ascii=True) + "\n",
            )
            return new


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OffGrid release guard</title>
<style>
 body { font: 15px system-ui, sans-serif; margin: 2rem; max-width: 70rem; background: #101715; color: #e7f0ea; }
 h1 { margin: 0 0 .25rem; } .muted { color: #93a69b; }
 .ok { color: #8de2a8; } .warn { color: #ffd27a; } .bad { color: #ff8f8f; } .fixed { color: #8fd7ff; }
 .card { border: 1px solid #2d4036; border-radius: 10px; padding: 1rem; margin: 1rem 0; }
 li { margin: .45rem 0; } code { color: #d8f3e4; }
</style>
</head>
<body>
<h1>OffGrid release guard</h1>
<div class="muted">Offline mirror health, repairs, and notifications.</div>
<div id="summary" class="card">Loading…</div>
<div id="checks"></div>
<div id="notifications" class="card"></div>
<div id="events" class="card"></div>
<script>
function el(tag, text, cls) { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; }
async function refresh() {
  const response = await fetch('/api/status', {cache: 'no-store'});
  const data = await response.json();
  const summary = document.getElementById('summary');
  summary.textContent = '';
  summary.appendChild(el('strong', data.healthy ? 'Healthy' : 'Attention needed', data.healthy ? 'ok' : 'bad'));
  summary.appendChild(el('div', 'Fixed: ' + (data.fixed.join(', ') || 'none'), 'fixed'));
  summary.appendChild(el('div', 'Needs a human: ' + (data.needs_human.join(', ') || 'none'), data.needs_human.length ? 'bad' : 'muted'));
  const serverError = data.server_error || data.error;
  if (serverError) summary.appendChild(el('div', serverError, 'bad'));
  const checks = document.getElementById('checks');
  checks.textContent = '';
  for (const check of data.checks) {
    const card = el('div', '', 'card');
    const label = check.fixed ? 'FIXED' : (check.ok ? 'ok' : (check.needs_human ? 'FAIL' : 'warn'));
    card.appendChild(el('strong', '[' + label + '] ' + check.name, check.fixed ? 'fixed' : (check.ok ? 'ok' : (check.needs_human ? 'bad' : 'warn'))));
    card.appendChild(el('div', check.detail));
    if (check.fix && !check.ok) card.appendChild(el('div', 'fix: ' + check.fix, 'muted'));
    checks.appendChild(card);
  }
  const notes = document.getElementById('notifications');
  notes.textContent = '';
  notes.appendChild(el('strong', 'Current notifications'));
  const list = el('ul');
  if (!data.notifications.length) list.appendChild(el('li', 'No current findings.'));
  for (const note of data.notifications) {
    list.appendChild(el('li', '[' + note.level + '] ' + note.message + (note.fix ? ' — ' + note.fix : '')));
  }
  notes.appendChild(list);
  const events = document.getElementById('events');
  events.textContent = '';
  events.appendChild(el('strong', 'Recent notified events'));
  const eventList = el('ul');
  if (!data.events.length) eventList.appendChild(el('li', 'No notifications yet.'));
  for (const note of data.events) {
    eventList.appendChild(el('li', '[' + note.level + '] ' + note.message));
  }
  events.appendChild(eventList);
}
refresh();
setInterval(refresh, 15000);
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "OffGridReleaseGuard/1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'",
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, payload: Mapping[str, Any]) -> None:
        self._send(
            code,
            json.dumps(payload, ensure_ascii=True, sort_keys=True).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        app = getattr(self.server, "guard_app", None)
        if app is None:
            self._json(503, {"error": "release guard is not ready"})
            return
        path = urlsplit(self.path).path
        if path == "/":
            self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/status":
            self._json(200, app.status())
        elif path == "/api/notifications":
            self._json(200, {"notifications": app.notifications()})
        elif path == "/health":
            status = app.status()
            self._json(200 if status.get("healthy") else 503, {
                "healthy": bool(status.get("healthy")),
                "needs_human": status.get("needs_human", []),
                "fixed": status.get("fixed", []),
                "error": status.get("error", ""),
            })
        elif path.startswith("/artifacts/"):
            app.serve_artifact(self, path[len("/artifacts/"):])
        else:
            self._json(404, {"error": "not found"})


class ReleaseGuardServer:
    """Serve the mirror dashboard, status, notifications, and local files."""

    def __init__(
        self,
        guard: ReleaseGuard,
        *,
        store: Optional[NotificationStore] = None,
        host: str = "127.0.0.1",
        port: int = 8790,
        interval: float = 300.0,
        on_notification: Optional[Callable[[Notification], None]] = None,
    ) -> None:
        self.guard = guard
        self.store = store
        self.host = host
        self.port = max(0, int(port))
        self.interval = max(1.0, float(interval))
        self.on_notification = on_notification
        self._httpd: Optional[OffGridHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._refresh_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._report = GuardReport(timestamp=time.time())
        self._server_error = ""
        self._events: List[Dict[str, Any]] = []

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def status(self) -> Dict[str, Any]:
        with self._lock:
            data = self._report.as_dict()
            data["server_error"] = self._server_error
            data["events"] = list(self._events)
            if self._server_error:
                data["healthy"] = False
                data["error"] = (
                    data["error"] + "; " if data["error"] else ""
                ) + self._server_error
            return data

    def notifications(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [item.as_dict() for item in self._report.notifications]

    def report_text(self) -> str:
        with self._lock:
            return self._report.as_text()

    def file_map(self) -> Dict[str, Path]:
        files: Dict[str, Path] = {}
        table = self.guard.table
        if table.is_file() and not table.is_symlink():
            files["python-tree-digests.txt"] = table
        for key in PLATFORM_ORDER:
            archive = self.guard.archives / f"{key}.tar.gz"
            if archive.is_file() and not archive.is_symlink():
                files[f"{key}.tar.gz"] = archive
        if self.guard.artifacts is not None and self.guard.artifacts.is_dir():
            for name in ARTIFACT_NAMES:
                item = self.guard.artifacts / name
                if item.is_file() and not item.is_symlink():
                    files.setdefault(name, item)
        return files

    def serve_artifact(self, handler: BaseHTTPRequestHandler, name: str) -> None:
        path = self.file_map().get(name)
        if path is None:
            handler._json(404, {"error": "artifact not found"})  # type: ignore[attr-defined]
            return
        try:
            size = path.stat().st_size
            handle = path.open("rb")
        except OSError as exc:
            handler._json(500, {"error": f"could not read artifact: {exc}"})  # type: ignore[attr-defined]
            return
        suffix = path.suffix.lower()
        content_type = {
            ".txt": "text/plain; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".sig": "text/plain; charset=utf-8",
        }.get(suffix, "application/octet-stream")
        try:
            handler.send_response(200)
            handler.send_header("Content-Type", content_type)
            handler.send_header("Content-Length", str(size))
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.end_headers()
            if handler.command != "HEAD":
                shutil.copyfileobj(handle, handler.wfile, length=256 * 1024)
        except OSError:
            return
        finally:
            handle.close()

    def refresh(self) -> GuardReport:
        report = self.guard.run()
        new: List[Notification] = list(report.notifications)
        store_error = ""
        if self.store is not None:
            try:
                new = self.store.record(report)
            except (OSError, GuardError) as exc:
                store_error = f"could not record notifications: {exc}"
        with self._lock:
            self._report = report
            self._server_error = store_error
            if new:
                self._events.extend(item.as_dict() for item in new)
                self._events = self._events[-100:]
        for notification in new:
            if self.on_notification is not None:
                try:
                    self.on_notification(notification)
                except Exception:  # noqa: BLE001 - a notifier must not stop the server
                    pass
        return report

    def _refresh_loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.refresh()
            except Exception as exc:  # noqa: BLE001 - keep serving status
                with self._lock:
                    self._server_error = f"{type(exc).__name__}: {exc}"

    def start(self) -> None:
        if self._httpd is not None:
            return
        self.refresh()
        from . import immune

        immune.protect(_Handler)
        httpd = OffGridHTTPServer((self.host, self.port), _Handler)
        httpd.guard_app = self  # type: ignore[attr-defined]
        immune.attach(httpd, self.guard.repo, "release")
        self._httpd = httpd
        self.port = int(httpd.server_address[1])
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        self._refresh_thread = threading.Thread(target=self._refresh_loop, daemon=True)
        self._refresh_thread.start()

    def serve_forever(self) -> None:
        self.start()
        thread = self._thread
        if thread is None:
            raise GuardError("release guard server did not start")
        stopped_by_owner = False
        try:
            thread.join()
            stopped_by_owner = self._stop.is_set()
        finally:
            self.stop()
        if not stopped_by_owner:
            raise GuardError("release guard HTTP server stopped unexpectedly")

    def stop(self) -> None:
        self._stop.set()
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        for thread in (self._thread, self._refresh_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2.0)
        self._thread = None
        self._refresh_thread = None


__all__ = [
    "ARTIFACT_NAMES",
    "Check",
    "GuardError",
    "GuardReport",
    "Notification",
    "NotificationStore",
    "ReleaseGuard",
    "ReleaseGuardServer",
]
