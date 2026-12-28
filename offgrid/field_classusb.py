"""Class-in-a-Box USB: package one Learning Center course for offline sharing.

A course is one Learning Center domain or one topic.  The build command writes
a self-contained folder with a manifest, JSON lessons, plain-text lessons, a
printable ``index.html`` and a README.  Copy that folder to a USB drive and
share it by hand.  OffGrid does not detect or write to USB hardware, and the
package contains no programs or network calls.

The lessons reuse the existing offline Learning Center content and fallback
lesson builder.  A package is study material, not a certificate or a safety
sign-off.  Every lesson keeps its safety text and stop lines.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from . import learning_content
from .field_p5common import (
    clean,
    fail,
    print_json,
    safety_block,
    safety_lines,
    stamp,
)
from .field_sources import source_records
from .learning_game import LearningError, LearningStore
from .path_safety import is_link_like

PACKAGE_SCHEMA = "offgrid-class-in-a-box/1"
MAX_TOPICS = 40
MAX_TITLE = 120
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_FILE_BYTES = 5 * 1024 * 1024

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "cisa-home-network",
    "nws-heat",
    "nws-cold",
    "cdc-co",
    "cdc-water-safe",
    "medlineplus-first-aid",
)

LIMITS = (
    "This package holds educational text from the offline Learning Center and "
    "is not a certificate, license or safety sign-off. It contains no programs, "
    "scripts or network calls. OffGrid does not detect a USB drive; copy the "
    "folder to the drive yourself. A lesson can be incomplete or wrong for your "
    "tools, location or skill level. Follow its safety text and stop lines, and "
    "get qualified help for hazardous work."
)

PRIVACY_NOTE = (
    "The package is built on this machine from built-in lessons and any custom "
    "topics already saved in your local Learning Center. Saved goals, project, "
    "region, emergency number and units are not copied into the package. It "
    "writes only to the folder you name. No account, cloud service, telemetry "
    "or upload is used."
)

SAFETY = safety_block(
    "class_in_a_box_learning_safety",
    why=(
        "Lessons about water, fire, electricity, repairs, food, weather and first "
        "aid can involve hazards that hurt or kill people. A short lesson cannot "
        "replace hands-on training, local rules or a qualified instructor. Files "
        "from an untrusted USB drive can also carry malware or unsafe advice."
    ),
    recognize=(
        "A lesson that skips a stop line or safety check; a recipe, repair or "
        "water step that conflicts with local officials or the product label; "
        "missing protective gear; a USB package with programs, scripts or links "
        "that were not expected; pressure to try hazardous work after reading only "
        "a short lesson; a dangerous task done alone."
    ),
    safe_procedure=(
        "Read the lesson safety text and field task before practice. Practice "
        "only low-risk skills first, with the right protective gear and a "
        "responsible adult or mentor nearby. Follow local rules and official "
        "sources. Do not open unexpected programs or scripts from a USB drive. "
        "Keep the package folder intact and check the manifest with verify before "
        "sharing it. For fire, electrical, gas, roof, tree, water rescue or "
        "medical work, get qualified help."
    ),
    stop_and_get_help=(
        "Stop if smoke, sparks, a gas smell, chest pain, trouble breathing, a "
        "burn, a shock, a fall or any injury happens. Call local emergency "
        "services and follow dispatcher instructions. Do not do hazardous work "
        "alone or without proper training."
    ),
    source_ids=SOURCE_IDS,
)


class ClassUsbError(ValueError):
    """A plain-language Class-in-a-Box input problem."""


class ClassUsbRefused(ClassUsbError):
    """An owner action was refused to keep files or limits safe."""


def _slug(value: Any, fallback: str = "lesson") -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return text[:60].rstrip("-") or fallback


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _plain_lesson(lesson: Mapping[str, Any], topic: Mapping[str, Any]) -> str:
    lines = [
        str(lesson.get("title") or topic.get("title") or "Lesson"),
        "=" * len(str(lesson.get("title") or topic.get("title") or "Lesson")),
        "",
        "Topic: " + str(topic.get("title") or ""),
        "Domain: " + str(lesson.get("domain") or topic.get("domain") or ""),
        "Estimated minutes: " + str(lesson.get("estimated_minutes") or ""),
        "",
        str(lesson.get("hook") or topic.get("summary") or ""),
        "",
        "Safety:",
    ]
    for item in lesson.get("safety") or topic.get("safety") or []:
        lines.append("- " + str(item))
    lines.append("")
    lines.append("Objectives:")
    for item in lesson.get("objectives") or []:
        lines.append("- " + str(item))
    lines.append("")
    lines.append("Steps:")
    for index, step in enumerate(lesson.get("steps") or [], 1):
        if not isinstance(step, Mapping):
            continue
        prompt = str(step.get("prompt") or step.get("question") or step.get("instruction") or step.get("title") or "")
        lines.append(f"{index}. [{step.get('type', 'step')}] {prompt}")
        explanation = str(step.get("explanation") or "")
        if explanation:
            lines.append("   Why: " + explanation)
        hint = str(step.get("hint") or "")
        if hint:
            lines.append("   Hint: " + hint)
    lines.append("")
    principles = lesson.get("principles") or []
    if principles:
        lines.append("Principles:")
        for item in principles:
            lines.append("- " + str(item))
        lines.append("")
    field_task = lesson.get("field_task") if isinstance(lesson.get("field_task"), Mapping) else {}
    if field_task:
        lines.append("Field task: " + str(field_task.get("title") or "Practice"))
        for step in field_task.get("steps") or []:
            lines.append("- " + str(step))
        for stop in field_task.get("stop_conditions") or []:
            lines.append("STOP: " + str(stop))
        lines.append("")
    sources = lesson.get("sources") or topic.get("sources") or []
    if sources:
        lines.append("Sources:")
        for row in sources:
            if isinstance(row, Mapping):
                lines.append(
                    f"- {row.get('publisher', '')}, {row.get('title', '')} ({row.get('url', '')})"
                )
        lines.append("")
    disclaimer = lesson.get("safety_disclaimer") or learning_content.GENERAL_SAFETY
    lines.append(str(disclaimer))
    return "\n".join(lines).strip() + "\n"


def _html_page(title: str, subtitle: str, lessons: Sequence[Mapping[str, Any]], manifest: Mapping[str, Any]) -> str:
    cards: List[str] = []
    for lesson in lessons:
        lines = ["<article class=\"lesson\">"]
        lines.append(f"  <h2>{html.escape(str(lesson.get('title') or 'Lesson'))}</h2>")
        lines.append(f"  <p class=\"meta\">Topic: {html.escape(str(lesson.get('topic_id') or ''))}</p>")
        lines.append(f"  <p>{html.escape(str(lesson.get('hook') or ''))}</p>")
        safety = lesson.get("safety") or []
        if safety:
            lines.append("  <div class=\"safety\"><strong>Safety and stop lines</strong><ul>")
            for item in safety:
                lines.append(f"    <li>{html.escape(str(item))}</li>")
            lines.append("  </ul></div>")
        lines.append("  <h3>Steps</h3><ol>")
        for step in lesson.get("steps") or []:
            if not isinstance(step, Mapping):
                continue
            prompt = step.get("prompt") or step.get("question") or step.get("instruction") or step.get("title") or ""
            lines.append(f"    <li>{html.escape(str(prompt))}</li>")
        lines.append("  </ol>")
        field_task = lesson.get("field_task") if isinstance(lesson.get("field_task"), Mapping) else {}
        if field_task:
            lines.append(f"  <h3>Field task: {html.escape(str(field_task.get('title') or 'Practice'))}</h3><ul>")
            for step in field_task.get("steps") or []:
                lines.append(f"    <li>{html.escape(str(step))}</li>")
            for stop in field_task.get("stop_conditions") or []:
                lines.append(f"    <li><strong>STOP:</strong> {html.escape(str(stop))}</li>")
            lines.append("  </ul>")
        sources = lesson.get("sources") or []
        if sources:
            lines.append("  <h3>Sources</h3><ul>")
            for row in sources:
                if isinstance(row, Mapping):
                    lines.append(
                        "    <li>"
                        + html.escape(f"{row.get('publisher', '')}, {row.get('title', '')}")
                        + " — "
                        + html.escape(str(row.get("url", "")))
                        + "</li>"
                    )
            lines.append("  </ul>")
        lines.append(f"  <p class=\"disclaimer\">{html.escape(learning_content.GENERAL_SAFETY)}</p>")
        lines.append("</article>")
        cards.append("\n".join(lines))
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{html.escape(title)}</title>\n"
        "<style>\n"
        "body{font-family:system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;line-height:1.5;color:#1b1b1b;background:#fff}\n"
        "h1{line-height:1.15}.meta{color:#555}.lesson{border-top:2px solid #333;margin-top:2rem;padding-top:1rem;break-inside:avoid}\n"
        ".safety{background:#fff5d6;border-left:5px solid #8a5a00;padding:.75rem 1rem}.disclaimer{font-size:.9rem;color:#444;border-top:1px solid #aaa;padding-top:.5rem}\n"
        "code{overflow-wrap:anywhere}@media print{body{margin:0;max-width:none}.lesson{break-inside:avoid}}\n"
        "</style>\n</head>\n<body>\n"
        f"<h1>{html.escape(title)}</h1>\n"
        f"<p class=\"meta\">{html.escape(subtitle)}</p>\n"
        f"<p class=\"meta\">Built {html.escape(str(manifest.get('created_at') or ''))} · "
        f"{int(manifest.get('topic_count') or 0)} topic(s) · Offline only. Not a certificate or safety sign-off.</p>\n"
        + "\n".join(cards)
        + "\n<footer><p class=\"disclaimer\">" + html.escape(LIMITS) + "</p></footer>\n</body>\n</html>\n"
    )


class ClassInABox:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _profile(self) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        try:
            store = LearningStore(self.root, clock=self.clock) if callable(self.clock) else LearningStore(self.root)
            state = store.load()
        except (LearningError, OSError, ValueError):
            return {}, []
        profile = state.get("profile") if isinstance(state.get("profile"), Mapping) else {}
        custom = profile.get("custom_topics") if isinstance(profile.get("custom_topics"), list) else []
        return dict(profile), [dict(row) for row in custom if isinstance(row, Mapping)]

    def _topics(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        profile, custom = self._profile()
        return learning_content.all_topics(custom), profile

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def courses(self) -> List[Dict[str, Any]]:
        topics, _profile = self._topics()
        domain_info = {row["id"]: row for row in learning_content.domains_summary()}
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for topic in topics:
            grouped.setdefault(str(topic.get("domain") or "custom"), []).append(topic)
        out: List[Dict[str, Any]] = []
        for domain, members in grouped.items():
            info = domain_info.get(domain, {"name": domain.title(), "description": "Local custom topics."})
            out.append(
                {
                    "id": domain,
                    "name": info.get("name", domain),
                    "description": info.get("description", ""),
                    "topic_count": len(members),
                    "topics": [
                        {
                            "id": topic["id"],
                            "title": topic.get("title", ""),
                            "risk": topic.get("risk", "low"),
                            "estimated_minutes": topic.get("estimated_minutes", 12),
                        }
                        for topic in members
                    ],
                }
            )
        out.sort(key=lambda row: str(row["name"]).casefold())
        return out

    def _resolve_course(self, spec: Any) -> Tuple[str, str, List[Dict[str, Any]]]:
        wanted = clean(spec, 100)
        if not wanted:
            raise ClassUsbError("choose a course with --course DOMAIN_OR_TOPIC")
        topics, _profile = self._topics()
        key = wanted.casefold()
        for course in self.courses():
            if key in {str(course["id"]).casefold(), str(course["name"]).casefold()}:
                members = [topic for topic in topics if str(topic.get("domain")) == course["id"]]
                if not members:
                    break
                return str(course["id"]), str(course["name"]), members
        for topic in topics:
            if key in {str(topic.get("id", "")).casefold(), str(topic.get("title", "")).casefold()}:
                return str(topic["id"]), str(topic.get("title") or topic["id"]), [topic]
        raise ClassUsbError(
            "course or topic not found: " + wanted + ". Run: offgrid class-in-a-box courses"
        )

    def build(self, course_spec: Any, out_dir: Any, *, title: Any = "") -> Dict[str, Any]:
        course_id, course_name, topics = self._resolve_course(course_spec)
        if len(topics) > MAX_TOPICS:
            raise ClassUsbRefused(
                f"that course has {len(topics)} topics; the package limit is {MAX_TOPICS}"
            )
        raw_out = str(out_dir or "").strip()
        if not raw_out:
            raise ClassUsbError("give an output folder with --out PATH")
        target = Path(raw_out).expanduser()
        if is_link_like(target):
            raise ClassUsbError("the output folder must not be a symbolic link")
        if target.exists() and not target.is_dir():
            raise ClassUsbError("the output path is a file, not a folder")
        if not target.parent.is_dir():
            raise ClassUsbError(f"the output parent folder was not found: {target.parent}")
        if target.exists() and any(target.iterdir()):
            raise ClassUsbRefused(
                "the output folder is not empty; choose a new folder. No files were deleted."
            )
        clean_title = clean(title, MAX_TITLE) or f"{course_name} course"
        # A package is meant to be shared.  Build plain lessons with no saved
        # personal profile fields (goal, project, region, emergency number or
        # units) while still keeping any custom topics the owner chose.
        shared_profile: Dict[str, Any] = {}
        lessons: List[Dict[str, Any]] = []
        items: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
        used_names: set = set()
        for topic in topics:
            try:
                lesson = learning_content.fallback_lesson(topic, profile=shared_profile, mastery=0.0, style="mixed")
            except Exception as exc:  # noqa: BLE001 - report the first lesson that cannot build
                raise ClassUsbError(f"lesson could not be built for {topic.get('id')}: {exc}") from None
            base = _slug(topic.get("id"), "lesson")
            ident = base
            suffix = 2
            while ident in used_names:
                ident = f"{base}-{suffix}"
                suffix += 1
            used_names.add(ident)
            lessons.append(lesson)
            items.append((ident, dict(topic), lesson))
        target.mkdir(parents=True, exist_ok=True)
        files: List[Dict[str, Any]] = []
        manifest_path = target / "class-in-a-box.json"
        manifest: Dict[str, Any] = {
            "schema": PACKAGE_SCHEMA,
            "version": 1,
            "title": clean_title,
            "course_id": course_id,
            "course_name": course_name,
            "created_at": stamp(self.clock),
            "topic_count": len(topics),
            "lesson_count": len(lessons),
            "topics": [{"id": topic["id"], "title": topic.get("title", "")} for topic in topics],
            "network_required": False,
            "executables": 0,
            "not_a_certificate": True,
            "safety": self.safety(),
            "limits": LIMITS,
            "files": [],
        }
        for ident, topic, lesson in items:
            lesson["class_usb_lesson_id"] = ident
            for name, payload in (
                (f"lessons/{ident}.json", _json_bytes(lesson)),
                (f"lessons/{ident}.txt", _plain_lesson(lesson, topic).encode("utf-8")),
            ):
                path = target / name
                _write_bytes(path, payload)
                files.append(
                    {"path": name, "bytes": len(payload), "sha256": _sha256_bytes(payload), "kind": "lesson"}
                )
        subtitle = f"{course_name} · {len(topics)} topic(s) · Offline Learning Center course"
        index_bytes = _html_page(clean_title, subtitle, lessons, manifest).encode("utf-8")
        _write_bytes(target / "index.html", index_bytes)
        files.append(
            {"path": "index.html", "bytes": len(index_bytes), "sha256": _sha256_bytes(index_bytes), "kind": "index"}
        )
        readme = (
            f"{clean_title}\n"
            "=" * len(clean_title)
            + "\n\n"
            "Offline Learning Center course packaged by OffGrid.\n"
            "Open index.html in a browser for the printable course, or open the\n"
            "lessons folder for JSON and plain-text lessons.\n\n"
            f"Course: {course_name} ({course_id})\n"
            f"Topics: {len(topics)}\n"
            f"Built: {manifest['created_at']}\n\n"
            "This folder has no programs, scripts or network calls. Copy it to a USB\n"
            "drive and share it by hand. It is study material, not a certificate or a\n"
            "safety sign-off. Read the safety text and stop lines in every lesson.\n\n"
            "Verify a copied package with:\n"
            "  offgrid class-in-a-box verify PATH\n\n"
            + LIMITS
            + "\n"
        ).encode("utf-8")
        _write_bytes(target / "README.txt", readme)
        files.append(
            {"path": "README.txt", "bytes": len(readme), "sha256": _sha256_bytes(readme), "kind": "readme"}
        )
        manifest["files"] = sorted(files, key=lambda row: row["path"])
        manifest["total_bytes"] = sum(int(row["bytes"]) for row in manifest["files"])
        manifest_bytes = _json_bytes(manifest)
        _write_bytes(manifest_path, manifest_bytes)
        return {
            "ok": True,
            "path": str(target),
            "title": clean_title,
            "course_id": course_id,
            "course_name": course_name,
            "topic_count": len(topics),
            "lesson_count": len(lessons),
            "file_count": len(files) + 1,
            "total_bytes": manifest["total_bytes"] + len(manifest_bytes),
            "manifest_sha256": _sha256_bytes(manifest_bytes),
            "network_required": False,
            "executables": 0,
            "message": (
                f"Built {len(lessons)} lesson(s) in {target}. Copy this folder to a USB "
                "drive yourself. Nothing was uploaded."
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def verify(self, package_dir: Any) -> Dict[str, Any]:
        raw = str(package_dir or "").strip()
        if not raw:
            raise ClassUsbError("name the package folder")
        root = Path(raw).expanduser()
        if is_link_like(root) or not root.is_dir():
            raise ClassUsbError(f"package folder was not found: {root}")
        manifest_path = root / "class-in-a-box.json"
        if is_link_like(manifest_path) or not manifest_path.is_file():
            raise ClassUsbError("class-in-a-box.json is missing from the package")
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise ClassUsbError("class-in-a-box.json is too large to verify")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise ClassUsbError(f"the package manifest could not be read: {exc}") from None
        if not isinstance(manifest, Mapping) or manifest.get("schema") != PACKAGE_SCHEMA:
            raise ClassUsbError("that folder is not a Class-in-a-Box package")
        if manifest.get("network_required") is not False or manifest.get("executables") != 0:
            raise ClassUsbError("the package manifest does not match the offline, no-executable rule")
        rows = manifest.get("files")
        if not isinstance(rows, list) or not rows:
            raise ClassUsbError("the package manifest lists no files")
        checked = 0
        total_bytes = 0
        listed: set = set()
        for row in rows:
            if not isinstance(row, Mapping):
                raise ClassUsbError("the package manifest has a malformed file entry")
            relative = str(row.get("path") or "")
            posix = PurePosixPath(relative) if relative else None
            if (
                not relative
                or posix is None
                or relative.startswith("/")
                or "\\" in relative
                or ":" in relative
                or posix.is_absolute()
                or posix.as_posix() != relative
                or any(part in ("", ".", "..") for part in relative.split("/"))
            ):
                raise ClassUsbError("the package manifest has an unsafe file path")
            if relative in listed:
                raise ClassUsbError("the package manifest lists the same file twice")
            listed.add(relative)
            path = root / relative
            guard_path = root
            for part in posix.parts:
                guard_path = guard_path / part
                if is_link_like(guard_path):
                    raise ClassUsbError("the package contains a symbolic link: " + relative)
            if not path.is_file():
                raise ClassUsbError("a file listed in the package is missing: " + relative)
            actual_size = path.stat().st_size
            if actual_size > MAX_PACKAGE_FILE_BYTES:
                raise ClassUsbError("package file is too large to verify: " + relative)
            expected_size = int(row.get("bytes") or 0)
            if actual_size != expected_size:
                raise ClassUsbError("size mismatch in package file: " + relative)
            data = path.read_bytes()
            if len(data) != expected_size:
                raise ClassUsbError("size mismatch in package file: " + relative)
            if _sha256_bytes(data) != str(row.get("sha256") or ""):
                raise ClassUsbError("SHA-256 mismatch in package file: " + relative)
            checked += 1
            total_bytes += len(data)
        for extra in sorted(root.rglob("*")):
            if is_link_like(extra):
                raise ClassUsbError(
                    "the package contains a symbolic link: " + extra.relative_to(root).as_posix()
                )
            if extra.is_file():
                relative = extra.relative_to(root).as_posix()
                if relative == "class-in-a-box.json":
                    continue
                if relative not in listed:
                    raise ClassUsbError(
                        "unexpected file in package (not in the manifest): " + relative
                    )
        return {
            "ok": True,
            "path": str(root),
            "title": clean(manifest.get("title"), MAX_TITLE),
            "course_id": clean(manifest.get("course_id"), 100),
            "topic_count": int(manifest.get("topic_count") or 0),
            "checked_files": checked,
            "total_bytes": total_bytes,
            "network_required": False,
            "executables": 0,
            "message": f"Package is intact: {checked} file(s) match the manifest. Nothing was changed.",
            "limits": LIMITS,
        }

    def status(self) -> Dict[str, Any]:
        topics, _profile = self._topics()
        courses = self.courses()
        return {
            "ok": True,
            "course_count": len(courses),
            "topic_count": len(topics),
            "courses": courses,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            "Class-in-a-Box USB",
            f"Courses: {data.get('course_count', 0)}  Topics: {data.get('topic_count', 0)}",
        ]
        for course in data.get("courses") or []:
            lines.append(f"- {course['id']}  {course['name']}  ({course['topic_count']} topics)")
        lines.append("Build with: offgrid class-in-a-box build --course DOMAIN --out FOLDER")
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["courses", "build", "verify", "status", "safety", "sources"],
        help="courses, build, verify, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="course name/id or package folder")
    parser.add_argument("--course", default="", help="build: Learning Center domain or topic id")
    parser.add_argument("--out", default="", help="build: new output folder for the package")
    parser.add_argument("--title", default="", help="build: optional course title")
    parser.add_argument("--package", default="", help="verify: package folder")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    packager = ClassInABox(workspace)
    try:
        if action == "courses":
            rows = packager.courses()
            if as_json:
                print_json({"ok": True, "courses": rows})
            else:
                for course in rows:
                    print(f"{course['id']}  {course['name']}  ({course['topic_count']} topics)")
            return 0
        if action == "build":
            result = packager.build(
                str(getattr(args, "course", "") or "").strip() or value,
                str(getattr(args, "out", "") or "").strip(),
                title=getattr(args, "title", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
                print("Open index.html in the package folder to read or print the course.")
            return 0
        if action == "verify":
            result = packager.verify(str(getattr(args, "package", "") or "").strip() or value)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = packager.status()
            if as_json:
                print_json(data)
            else:
                print(packager.format_status(data))
            return 0
        if action == "safety":
            block = packager.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = packager.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Class-in-a-Box could not finish", "unknown action", as_json)
        return 2
    except ClassUsbError as exc:
        fail("Class-in-a-Box could not finish", str(exc), as_json, refused=isinstance(exc, ClassUsbRefused))
        return 1 if isinstance(exc, ClassUsbRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Class-in-a-Box could not finish", str(exc), as_json)
        return 2


__all__ = [
    "ClassInABox",
    "ClassUsbError",
    "ClassUsbRefused",
    "LIMITS",
    "MAX_TOPICS",
    "PACKAGE_SCHEMA",
    "PRIVACY_NOTE",
    "SAFETY",
    "SOURCE_IDS",
    "add_arguments",
    "handle_cli",
]
