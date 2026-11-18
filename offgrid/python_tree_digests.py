"""Canonical pinned Python runtime tree digests.

The private runtime archives are pinned by URL and SHA-256 in
``launch/bootstrap.sh`` and ``launch/bootstrap.ps1``.  This module reads those
pins, verifies the archives, extracts each runtime in an isolated directory,
and recomputes ``offgrid-tree-v1`` with :mod:`offgrid.runtime_identity`.  It
then compares the generated values with ``launch/python-tree-digests.txt``.

The release gate can download the pinned archives, or run entirely offline
against a local mirror with ``offline=True``.  Extraction is intended for a
POSIX host: the archives carry the executable bits for macOS, Linux and
Windows in their tar metadata, and a POSIX extraction preserves them for the
canonical digest.  The Windows bootstrap uses the same digest.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from . import runtime_identity
from .downloads import DownloadError, download, sha256_file
from .fullbundle import extract

TABLE_NAME = Path("launch") / "python-tree-digests.txt"
PLATFORM_ORDER = (
    "darwin-arm64",
    "darwin-x64",
    "linux-arm64",
    "linux-x64",
    "windows-arm64",
    "windows-x64",
)
DEFAULT_HEADER = """# offgrid-tree-v1 digests for the pinned private Python runtime.
#
# These values cover the exact python-build-standalone archives selected by
# launch/bootstrap.sh and launch/bootstrap.ps1. Regenerate them with:
#   python3 scripts/reproducible_python_tree_digests.py --repo . --write
#
# The tree excludes .offgrid-runtime.json, .pyc/.pyo files and __pycache__.
# On Windows, CPython marks .exe/.bat/.cmd/.com files executable, matching
# os.stat(); the other regular files are recorded as "-".
#
# These are the canonical archive trees. A full-bundle build dereferences file
# symlinks for exFAT and rewrites this table with the one flattened digest it
# actually ships, so every installed bundle has exactly one expected digest.
"""
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
SHELL_URL_RE = re.compile(
    r"https://github\.com/astral-sh/python-build-standalone/releases/download/"
    r"(?P<release>[0-9]+)/cpython-(?P<version>[^/%\"\s]+)%2B(?P=release)-"
    r"\$\{TRIPLE\}-install_only\.tar\.gz"
)
POWERSHELL_URL_RE = re.compile(
    r"https://github\.com/astral-sh/python-build-standalone/releases/download/"
    r"(?P<release>[0-9]+)/cpython-(?P<version>[^/%\"\s]+)%2B(?P=release)-"
    r"\$Triple-install_only\.tar\.gz"
)
SHELL_ENTRY_RE = re.compile(
    r"^[ \t]*(?P<platform>darwin|linux)/(?P<arch>arm64|x64)\)[ \t]*\r?\n"
    r"[ \t]*TRIPLE=\"(?P<triple>[^\"]+)\"[ \t]*\r?\n"
    r"[ \t]*PINNED_SHA256=\"(?P<sha256>[0-9a-f]{64})\"[ \t]*$",
    re.MULTILINE,
)
POWERSHELL_ARM_RE = re.compile(
    r"if \(\$Machine -eq \"ARM64\"\) \{\s*"
    r"\$Triple = \"(?P<triple>[^\"]+)\"\s*"
    r"\$PinnedSha256 = \"(?P<sha256>[0-9a-f]{64})\""
)
POWERSHELL_X64_RE = re.compile(
    r"\} elseif \(\$Machine -eq \"AMD64\" -or\s*"
    r"\$env:PROCESSOR_ARCHITEW6432 -eq \"AMD64\"\) \{\s*"
    r"\$Triple = \"(?P<triple>[^\"]+)\"\s*"
    r"\$PinnedSha256 = \"(?P<sha256>[0-9a-f]{64})\""
)


class ReproError(RuntimeError):
    """A pinned archive, digest, or table could not be checked."""


@dataclass(frozen=True)
class PinnedArchive:
    platform: str
    url: str
    sha256: str


@dataclass(frozen=True)
class ReproResult:
    digests: Dict[str, str]
    errors: Tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> Dict[str, Any]:
        return {
            "platforms": dict(self.digests),
            "ok": self.ok,
            "errors": list(self.errors),
        }


def _url(release: str, version: str, triple: str) -> str:
    return (
        "https://github.com/astral-sh/python-build-standalone/"
        f"releases/download/{release}/cpython-{version}%2B{release}-"
        f"{triple}-install_only.tar.gz"
    )


def _add_pin(
    pins: Dict[str, PinnedArchive],
    platform: str,
    triple: str,
    sha256: str,
    *,
    release: str,
    version: str,
) -> None:
    if platform in pins:
        raise ReproError(f"duplicate pin for {platform}")
    pins[platform] = PinnedArchive(
        platform=platform,
        url=_url(release, version, triple),
        sha256=sha256,
    )


def pins_from_sources(
    shell_text: str,
    powershell_text: str,
) -> Dict[str, PinnedArchive]:
    """Parse the launchers' pinned runtime URLs and archive hashes."""
    shell_url = SHELL_URL_RE.search(shell_text)
    powershell_url = POWERSHELL_URL_RE.search(powershell_text)
    if shell_url is None or powershell_url is None:
        raise ReproError(
            "could not read the pinned Python archive URLs from the launchers"
        )
    release = shell_url.group("release")
    version = shell_url.group("version")
    if (
        powershell_url.group("release") != release
        or powershell_url.group("version") != version
    ):
        raise ReproError(
            "launch/bootstrap.sh and launch/bootstrap.ps1 pin different "
            "Python releases"
        )

    pins: Dict[str, PinnedArchive] = {}
    for match in SHELL_ENTRY_RE.finditer(shell_text):
        key = f"{match.group('platform')}-{match.group('arch')}"
        _add_pin(
            pins,
            key,
            match.group("triple"),
            match.group("sha256"),
            release=release,
            version=version,
        )
    for regex, key in (
        (POWERSHELL_ARM_RE, "windows-arm64"),
        (POWERSHELL_X64_RE, "windows-x64"),
    ):
        match = regex.search(powershell_text)
        if match is None:
            raise ReproError(f"could not read the pinned {key} archive")
        _add_pin(
            pins,
            key,
            match.group("triple"),
            match.group("sha256"),
            release=release,
            version=version,
        )

    expected = set(PLATFORM_ORDER)
    missing = expected - set(pins)
    extra = set(pins) - expected
    if missing or extra:
        details = []
        if missing:
            details.append("missing " + ", ".join(sorted(missing)))
        if extra:
            details.append("unexpected " + ", ".join(sorted(extra)))
        raise ReproError(
            "the launchers do not pin exactly the shipped Python platforms: "
            + "; ".join(details)
        )
    return {key: pins[key] for key in PLATFORM_ORDER}


def read_pins(repo: Path) -> Dict[str, PinnedArchive]:
    repo = Path(repo).resolve()
    shell = repo / "launch" / "bootstrap.sh"
    powershell = repo / "launch" / "bootstrap.ps1"
    try:
        shell_text = shell.read_text(encoding="utf-8")
        powershell_text = powershell.read_text(encoding="utf-8")
    except OSError as exc:
        raise ReproError(f"could not read launcher pins: {exc}") from exc
    return pins_from_sources(shell_text, powershell_text)


def parse_table(text: str) -> Dict[str, str]:
    entries: Dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) != 2:
            raise ReproError(f"malformed digest table line {number}: {line!r}")
        key, digest = parts
        if key in entries:
            raise ReproError(f"duplicate digest table entry for {key}")
        if DIGEST_RE.fullmatch(digest) is None:
            raise ReproError(f"invalid digest table entry for {key}")
        entries[key] = digest
    return entries


def compare_table(
    expected: Mapping[str, str], shipped: Mapping[str, str]
) -> Tuple[str, ...]:
    errors = []
    missing = [key for key in PLATFORM_ORDER if key not in shipped]
    extra = sorted(set(shipped) - set(expected))
    if missing:
        errors.append("missing entries: " + ", ".join(missing))
    if extra:
        errors.append("unexpected entries: " + ", ".join(extra))
    for key in PLATFORM_ORDER:
        if key in shipped and key in expected and shipped[key] != expected[key]:
            errors.append(
                f"stale {key}: shipped {shipped[key]}, expected {expected[key]}"
            )
    if not errors and set(shipped) != set(expected):
        errors.append("the digest table does not cover exactly the pinned platforms")
    return tuple(errors)


def render_table(digests: Mapping[str, str], existing: str = "") -> str:
    header = [
        line for line in existing.splitlines() if line.strip().startswith("#")
    ]
    if not header:
        header = DEFAULT_HEADER.strip().splitlines()
    entries = [f"{key} {digests[key]}" for key in PLATFORM_ORDER]
    return "\n".join(header) + "\n\n" + "\n".join(entries) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def verify_local_archive(path: Path, expected_sha256: str, label: str) -> Path:
    """Verify one already-downloaded pin without touching the network."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ReproError(f"missing local archive for {label}: {path}")
    try:
        actual = sha256_file(path)
    except OSError as exc:
        raise ReproError(f"could not read local archive for {label}: {path}: {exc}") from exc
    if actual != expected_sha256:
        raise ReproError(
            f"local archive for {label} does not match its pin: {path} "
            f"(expected {expected_sha256}, got {actual})"
        )
    return path


def write_table(path: Path, digests: Mapping[str, str], existing: str = "") -> Path:
    """Atomically write the canonical table, preserving existing comments."""
    path = Path(path)
    try:
        _write_atomic(path, render_table(digests, existing))
    except OSError as exc:
        raise ReproError(f"could not write {path}: {exc}") from exc
    return path


def compute_digests(
    pins: Mapping[str, PinnedArchive],
    *,
    archive_dir: Optional[Path] = None,
    downloader: Callable[..., Path] = download,
    offline: bool = False,
) -> Dict[str, str]:
    """Verify and hash the pinned archives without executing them.

    With ``offline=True`` every archive must already be present in
    ``archive_dir`` and match its pinned SHA-256; nothing is downloaded.
    """
    if os.name != "posix":
        raise ReproError(
            "the pinned runtime digest gate needs a POSIX host to preserve "
            "the tar executable bits; run it on Linux or macOS"
        )
    if offline and archive_dir is None:
        raise ReproError("offline checks need --archive-dir with the pinned archives")
    with tempfile.TemporaryDirectory(prefix="offgrid-python-digests-") as temp:
        root = Path(temp)
        cache = Path(archive_dir) if archive_dir is not None else root / "archives"
        cache.mkdir(parents=True, exist_ok=True)
        trees = root / "trees"
        trees.mkdir()
        digests: Dict[str, str] = {}
        for key in PLATFORM_ORDER:
            pin = pins.get(key)
            if pin is None:
                raise ReproError(f"no pinned archive for {key}")
            archive = cache / f"{key}.tar.gz"
            if offline:
                verify_local_archive(archive, pin.sha256, key)
            else:
                try:
                    downloader(
                        pin.url,
                        archive,
                        expected_sha256=pin.sha256,
                        timeout=120,
                        user_agent="offgrid-release-check/1",
                    )
                except (DownloadError, OSError) as exc:
                    raise ReproError(f"could not fetch {key}: {exc}") from exc
            destination = trees / key
            try:
                extract(archive, destination)
                runtime = destination / "python"
                if runtime.is_symlink() or not runtime.is_dir():
                    raise ReproError(
                        f"{key} archive does not contain a python directory"
                    )
                digest = runtime_identity.tree_digest(runtime).digest
            except ReproError:
                raise
            except (Exception, SystemExit) as exc:
                raise ReproError(f"could not read {key} runtime: {exc}") from exc
            finally:
                shutil.rmtree(destination, ignore_errors=True)
            if DIGEST_RE.fullmatch(digest) is None:
                raise ReproError(f"{key} produced an invalid tree digest")
            digests[key] = digest
        return digests


def check_reproducible(
    repo: Path,
    *,
    table: Optional[Path] = None,
    archive_dir: Optional[Path] = None,
    downloader: Callable[..., Path] = download,
    offline: bool = False,
) -> ReproResult:
    repo = Path(repo).resolve()
    table_path = Path(table) if table is not None else repo / TABLE_NAME
    if not table_path.is_absolute():
        table_path = repo / table_path
    if archive_dir is not None:
        archive_dir = Path(archive_dir)
        if not archive_dir.is_absolute():
            archive_dir = repo / archive_dir
    if not table_path.is_file():
        raise ReproError(f"the Python runtime digest table is missing: {table_path}")
    try:
        shipped = parse_table(table_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ReproError(f"could not read {table_path}: {exc}") from exc
    digests = compute_digests(
        read_pins(repo),
        archive_dir=archive_dir,
        downloader=downloader,
        offline=offline,
    )
    return ReproResult(digests=digests, errors=compare_table(digests, shipped))
