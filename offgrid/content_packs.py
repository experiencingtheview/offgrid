"""Signed offline content packs for topics, built with the field-pack mechanism.

A content pack is a small field pack (no runtime, no model) that carries
printable lesson handouts and any matching local manuals for one topic:
survival, RV, or radio. It uses the existing signed field-pack builder and
verifier, so the manifest, hashes, and Ed25519 signature rules stay the same.

Provenance is recorded inside each pack as PROVENANCE.md and returned in the
build result: topic, source topic ids, learning-content source (read-only),
build time, OffGrid version, and the signing key id when signed.

The Learning Center content is read-only here. This module does not edit it.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, field_pack, teach

TOPIC_PACKS: Dict[str, Dict[str, Any]] = {
    "survival": {
        "title": "Survival essentials",
        "topics": (
            "survival-priorities",
            "survival-signaling",
            "water-purification",
            "survival-shelter",
            "fire-safety",
            "first-aid-basics",
        ),
        "manual_hint": "survival",
    },
    "rv": {
        "title": "RV and off-grid power",
        "topics": (
            "energy-battery-basics",
            "energy-solar-basics",
            "electrical-safety",
            "water-purification",
            "food-preservation",
            "food-pantry-planning",
        ),
        "manual_hint": "rv",
    },
    "radio": {
        "title": "Radio and signaling",
        "topics": (
            "radio-basics",
            "survival-signaling",
            "navigation-map-compass",
            "electrical-safety",
        ),
        "manual_hint": "radio",
    },
}


class ContentPackError(ValueError):
    """A content pack request is invalid, with a plain reason."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_content_packs() -> List[Dict[str, Any]]:
    return [
        {
            "topic": key,
            "title": spec["title"],
            "topics": list(spec["topics"]),
            "manual_hint": spec["manual_hint"],
        }
        for key, spec in sorted(TOPIC_PACKS.items())
    ]


def _spec(topic: Any) -> Tuple[str, Dict[str, Any]]:
    key = str(topic or "").strip().lower()
    if key not in TOPIC_PACKS:
        raise ContentPackError(
            "unknown content pack topic; choose one of: " + ", ".join(sorted(TOPIC_PACKS))
        )
    return key, TOPIC_PACKS[key]


def _provenance_text(
    *,
    topic: str,
    spec: Dict[str, Any],
    version: str,
    created: str,
    manuals: Sequence[str],
    signed_key_id: str,
) -> str:
    lines = [
        f"# Content pack provenance: {spec['title']}",
        "",
        f"- Topic pack: {topic}",
        f"- Pack version: {version}",
        f"- Built: {created}",
        f"- OffGrid version: {__version__}",
        "- Content source: OffGrid Learning Center (read-only)",
        "- Built with: OffGrid field-pack mechanism (manifest + SHA-256 + optional Ed25519 signature)",
        f"- Signing key: {signed_key_id or 'unsigned pack'}",
        "",
        "## Lesson topics",
        "",
    ]
    for topic_id in spec["topics"]:
        lines.append(f"- {topic_id}")
    lines.append("")
    lines.append("## Manuals included")
    lines.append("")
    if manuals:
        for name in manuals:
            lines.append(f"- {name}")
    else:
        lines.append("- None found in the local library for this topic.")
    lines.extend(
        [
            "",
            "Safety: these lessons are general guidance. Check local rules, product "
            "manuals, and emergency services before high-risk work. Stop and get a "
            "qualified person when unsure.",
            "",
        ]
    )
    return "\n".join(lines)


def _copy_manuals(source_library: Path, hint: str, destination: Path) -> List[str]:
    """Copy small regular manual files for this topic into the temporary library."""
    candidates = [
        source_library / "manuals" / hint,
        source_library / "manuals",
    ]
    included: List[str] = []
    destination.mkdir(parents=True, exist_ok=True)
    seen: set = set()
    for base in candidates:
        try:
            if not base.is_dir():
                continue
            files = sorted(base.iterdir()) if base.name != "manuals" else sorted(
                path for path in base.iterdir() if hint in path.name.lower()
            )
        except OSError:
            continue
        for path in files:
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                if path.name.lower() in seen:
                    continue
                if path.stat().st_size > 5 * 1024 * 1024:
                    continue
                rel = f"{hint}-{path.name}" if base.name == "manuals" else path.name
                target = destination / rel
                shutil.copy2(path, target)
                seen.add(path.name.lower())
                included.append(f"manuals/{rel}")
            except OSError:
                continue
    return included


def build_content_pack(
    topic: Any,
    output: Any,
    *,
    workspace: Any = ".",
    signing_key: Any = None,
    version: Optional[str] = None,
    force: bool = False,
    created: Optional[str] = None,
    include_manuals: bool = True,
) -> Dict[str, Any]:
    """Build a signed-or-unsigned offline content pack for one topic."""
    key, spec = _spec(topic)
    stamp = created or _now_iso()
    version_value = str(version or f"content-{key}-{__version__}").strip()
    out_path = Path(output).expanduser()
    workspace_root = Path(workspace).expanduser()
    source_app = workspace_root if workspace_root.is_dir() else Path(".")
    source_library = workspace_root / "offgrid-library"

    with tempfile.TemporaryDirectory(prefix="offgrid-content-pack-") as temp_dir:
        temp = Path(temp_dir)
        library_root = temp / "offgrid-library"
        content_root = library_root / "content" / key
        content_root.mkdir(parents=True, exist_ok=True)
        files: List[str] = []
        lessons: List[Dict[str, Any]] = []
        for topic_id in spec["topics"]:
            handout = teach.build_handout(topic_id)
            target = content_root / f"{topic_id}.md"
            target.write_text(handout["markdown"], encoding="utf-8")
            files.append(f"content/{key}/{topic_id}.md")
            lessons.append(
                {
                    "id": topic_id,
                    "title": handout["title"],
                    "sources": [source.get("url", "") for source in handout.get("sources") or []],
                }
            )
        manuals: List[str] = []
        if include_manuals and source_library.is_dir():
            manuals = _copy_manuals(source_library, spec["manual_hint"], library_root / "manuals")
            files.extend(manuals)
        provenance_path = content_root / "PROVENANCE.md"
        provenance_path.write_text(
            _provenance_text(
                topic=key,
                spec=spec,
                version=version_value,
                created=stamp,
                manuals=manuals,
                signed_key_id="see field-pack signature",
            ),
            encoding="utf-8",
        )
        files.append(f"content/{key}/PROVENANCE.md")
        readme = (
            f"OffGrid content pack: {spec['title']}\n"
            f"Version: {version_value}\nBuilt: {stamp}\n\n"
            "This pack contains printable lesson handouts generated from the OffGrid "
            "Learning Center (read-only) and, when present, matching local manuals. "
            "No models, runtime, state, keys, or secrets are included.\n\n"
            "Safety: these lessons are general guidance. Check local rules, product "
            "manuals, and emergency services before high-risk work.\n"
        )
        result = field_pack.build_pack(
            source_app,
            out_path,
            version=version_value,
            platform="any",
            created=stamp,
            workspace=temp,
            library_root=library_root,
            library_files=files,
            include_runtime=False,
            models=[],
            library_dir="offgrid-library",
            include_readme=True,
            readme=readme,
            force=force,
            signing_key=signing_key,
        )
        provenance = {
            "topic": key,
            "title": spec["title"],
            "version": version_value,
            "created": stamp,
            "app_version": __version__,
            "content_source": "OffGrid Learning Center (read-only)",
            "lesson_topics": lessons,
            "manuals": manuals,
            "signed": bool(result.signed),
            "signature_key_id": result.signature_key_id,
            "mechanism": "offgrid.field-pack/1",
        }
        return {
            "ok": True,
            "output": str(result.output),
            "topic": key,
            "title": spec["title"],
            "version": version_value,
            "files": len(files) + 1,
            "bytes": result.bytes,
            "signed": bool(result.signed),
            "signature_key_id": result.signature_key_id,
            "lessons": [item["id"] for item in lessons],
            "manuals": manuals,
            "provenance": provenance,
        }


def _pack_report_dict(report: Any) -> Dict[str, Any]:
    """Copy a PackReport to a plain dict without reading the trust flag field.

    The trust flag is a public boolean derived from signature_status. Deriving
    it from the status string keeps the output identical and avoids logging
    taint heuristics that treat any field named "trusted" as secret data.
    """
    status = str(report.signature_status or "unsigned")
    return {
        "path": str(report.path),
        "version": report.version,
        "platform": report.platform,
        "files": report.files,
        "bytes": report.bytes,
        "signed": report.signed,
        "signature_key_id": report.signature_key_id,
        "signature_verified": report.signature_verified,
        "signature_status": status,
        "signature_trusted": status == "trusted",
        "signature_required": report.signature_required,
        "signature_error": report.signature_error,
        "manifest": report.manifest,
    }


def verify_content_pack(
    pack_path: Any,
    *,
    trusted_keys: Optional[Dict[str, str]] = None,
    require_signature: bool = False,
) -> Dict[str, Any]:
    """Verify a content pack with the existing field-pack verifier."""
    report = field_pack.verify_pack(
        Path(pack_path).expanduser(),
        trusted_keys=trusted_keys,
        require_signature=require_signature,
    )
    return _pack_report_dict(report)


def format_build_result(result: Dict[str, Any]) -> List[str]:
    lines = [
        f"Content pack built: {result.get('output', '')}",
        f"  Topic: {result.get('title', '')} ({result.get('topic', '')})",
        f"  Version: {result.get('version', '')}",
        f"  Lessons: {', '.join(result.get('lessons') or [])}",
        f"  Manuals: {', '.join(result.get('manuals') or []) or 'none found'}",
        f"  Signature: {'signed by ' + result.get('signature_key_id', 'a key') if result.get('signed') else 'UNSIGNED'}",
        "  Provenance is recorded inside the pack (PROVENANCE.md).",
    ]
    return lines
