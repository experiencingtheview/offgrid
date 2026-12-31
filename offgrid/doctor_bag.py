"""OffGrid Doctor's Bag: a self-contained diagnostic folder for a USB stick.

The bag checks another OffGrid computer read-only. It does not supply an
operating system image and it does not repair or delete anything. To boot a
scavenged laptop, use a trusted live USB/DVD you already have, then run the
bag from another USB stick or mounted drive.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import safety_cards
from .round6_common import Round6Error, clean_text, now_iso

SCHEMA = "offgrid.doctor-bag/1"
BAG_FILES = ("README.md", "doctor_bag.py", "manifest.json", "checksums.sha256")


class DoctorBagError(Round6Error):
    """The Doctor's Bag could not be built, verified, or run."""


def _script_source() -> Path:
    return Path(__file__).with_name("doctor_bag_script.py")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _readme(label: str, created_at: str) -> str:
    return f"""# OffGrid Doctor's Bag

Built by OffGrid on {created_at}. Label: {label or 'not set'}.

This folder is a read-only diagnostic helper for another OffGrid computer.
It is not an operating system image. It does not repair, format, or delete.

## What you need

- A trusted live USB or DVD operating system that you already have (OffGrid
  does not supply one), or a computer that already starts normally.
- This Doctor's Bag folder on a USB stick or drive.
- Python 3.9 or newer on the computer that runs the helper. Most live Linux
  systems include it.

## Steps

1. Back up the computer's files first, or remove drives that hold data you
   cannot lose.
2. If the computer will not start, insert your trusted live USB, open the
   one-time boot menu, and pick the USB entry. Do not pick install or format.
3. Once the live system is running, plug in the Doctor's Bag drive and open a
   terminal in this folder.
4. Run: `python3 doctor_bag.py --check-dir /path/to/OffGrid-folder`
5. To save the report on the USB drive, add: `--out /path/to/report.txt`.
   The helper refuses to overwrite an existing report file.
6. Read the report. It shows OK, WARN, and FAIL lines with a next step for
   each warning or failure.

## Safety

{safety_cards.get_card('boot_usb')['stop_line']}

## Limits

- OffGrid does not create a bootable operating system here.
- The helper runs only read checks plus a small temporary-folder write test.
- It does not connect to the network.
- It does not replace a qualified repair person for hardware faults.
"""


def build_bag(workspace: Any, target_dir: Any, *, label: Any = "") -> Dict[str, Any]:
    target = Path(target_dir).expanduser()
    if target.exists():
        raise DoctorBagError(f"Refusing to overwrite existing folder {target}. Choose a new folder for the Doctor's Bag.")
    try:
        target.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise DoctorBagError(f"Could not create the Doctor's Bag folder: {exc}") from None
    created_at = now_iso()
    clean_label = clean_text(label, 60, "label")
    try:
        (target / "doctor_bag.py").write_text(_script_source().read_text(encoding="utf-8"), encoding="utf-8")
        (target / "README.md").write_text(_readme(clean_label, created_at), encoding="utf-8")
    except OSError as exc:
        raise DoctorBagError(f"Could not write the Doctor's Bag files: {exc}") from None
    files = {}
    checksum_lines = []
    for name in ("README.md", "doctor_bag.py"):
        path = target / name
        digest = _sha256(path)
        files[name] = {"sha256": digest, "size": path.stat().st_size}
        checksum_lines.append(f"{digest}  {name}")
    manifest = {
        "schema": SCHEMA,
        "version": "1.0",
        "created_at": created_at,
        "label": clean_label,
        "files": files,
        "read_only_helper": True,
        "ships_operating_system": False,
        "note": "Diagnostic folder only. Use a trusted live operating system you already have to boot a computer that will not start.",
    }
    try:
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (target / "checksums.sha256").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    except OSError as exc:
        raise DoctorBagError(f"Could not write the Doctor's Bag manifest: {exc}") from None
    return {
        "ok": True,
        "bag_dir": str(target),
        "created_at": created_at,
        "label": clean_label,
        "files": sorted(BAG_FILES),
        "read_only_helper": True,
        "ships_operating_system": False,
        "message": "Doctor's Bag ready. Copy this folder to a USB stick and read README.md before use.",
        "safety": safety_cards.get_card("boot_usb"),
    }


def verify_bag(bag_dir: Any) -> Dict[str, Any]:
    root = Path(bag_dir).expanduser()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise DoctorBagError(f"No manifest.json found in {root}. This is not a Doctor's Bag folder.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DoctorBagError(f"Could not read manifest.json: {exc}") from None
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise DoctorBagError("This manifest is not an OffGrid Doctor's Bag manifest.")
    listed = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    missing, mismatched, unsafe = [], [], []
    resolved_root = root.resolve()
    for name, expected in sorted(listed.items()):
        raw_name = str(name)
        path = root / raw_name
        try:
            resolved = path.resolve()
            resolved.relative_to(resolved_root)
        except (OSError, ValueError):
            unsafe.append(raw_name)
            continue
        if not isinstance(expected, dict):
            unsafe.append(raw_name)
            continue
        if path.is_symlink() or not path.is_file():
            missing.append(raw_name)
            continue
        if path.stat().st_size != expected.get("size") or _sha256(path) != expected.get("sha256"):
            mismatched.append(raw_name)
    extra = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and str(path.relative_to(root)) not in set(listed) | {"manifest.json", "checksums.sha256"}
    )
    baseline = {"manifest.json", "checksums.sha256"}
    listed_names = set(listed) | baseline
    extra = [name for name in extra if name not in listed_names]
    ok = not missing and not mismatched and not unsafe
    return {
        "ok": ok,
        "bag_dir": str(root),
        "manifest_ok": True,
        "listed_files": len(listed),
        "missing": missing,
        "mismatched": mismatched,
        "unsafe": unsafe,
        "unlisted": extra,
        "ships_operating_system": False,
        "note": (
            "All listed bag files match the manifest."
            if ok
            else "Bag verification failed. Rebuild the bag on a new folder and do not run a changed helper."
        )
        + (" Unlisted files were found; they are not part of the bag." if extra else ""),
    }


def format_verify(report: Dict[str, Any]) -> List[str]:
    lines = [f"Doctor's Bag: {'OK' if report['ok'] else 'NOT verified'} ({report['bag_dir']})"]
    lines.append(f"  Listed files: {report['listed_files']}")
    if report["missing"]:
        lines.append("  Missing: " + ", ".join(report["missing"]))
    if report["mismatched"]:
        lines.append("  Changed: " + ", ".join(report["mismatched"]))
    if report.get("unsafe"):
        lines.append("  Unsafe paths refused: " + ", ".join(report["unsafe"]))
    if report["unlisted"]:
        lines.append("  Unlisted files: " + ", ".join(report["unlisted"]))
    lines.append("  " + report["note"])
    return lines


def run_diagnostics(
    bag_dir: Any,
    *,
    check_dir: Any = "",
    output: Any = "",
    timeout: int = 30,
) -> Dict[str, Any]:
    root = Path(bag_dir).expanduser()
    script = root / "doctor_bag.py"
    if not script.is_file():
        raise DoctorBagError(f"doctor_bag.py not found in {root}.")
    verification = verify_bag(root)
    if not verification["ok"]:
        raise DoctorBagError("The Doctor's Bag failed its own integrity check. Rebuild it before running.")
    command = [sys.executable, str(script), "--json"]
    if str(check_dir or "").strip():
        command += ["--check-dir", str(Path(check_dir).expanduser())]
    if str(output or "").strip():
        command += ["--out", str(Path(output).expanduser())]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DoctorBagError(f"Could not run the Doctor's Bag helper: {exc}") from None
    try:
        report = json.loads(completed.stdout) if completed.stdout.strip().startswith("{") else None
    except ValueError:
        report = None
    if not isinstance(report, dict):
        raise DoctorBagError("The Doctor's Bag helper did not return a valid report.")
    schema_ok = report.get("schema") == "offgrid.doctor-report/1"
    fail_count = int((report.get("counts") or {}).get("fail", 0) or 0)
    return {
        "ok": schema_ok and fail_count == 0,
        "returncode": completed.returncode,
        "report": report,
        "stderr": completed.stderr.strip(),
        "output_file": str(Path(output).expanduser()) if str(output or "").strip() else "",
        "read_only": True,
    }


def format_build(result: Dict[str, Any]) -> List[str]:
    lines = [
        f"Doctor's Bag built: {result['bag_dir']}",
        f"  Files: {', '.join(result['files'])}",
        f"  {result['message']}",
        "  OffGrid does not supply an operating system image. Use a trusted live USB/DVD you already have.",
    ]
    lines.extend(safety_cards.format_card(result["safety"]))
    return lines
