"""Printable field packets for the OffGrid Command Center.

A field packet is a small, self-contained handout built from the local
emergency cards, field checklists, saved notes and imported manuals.  It is
generated on this computer and stays plain HTML, Markdown and text: no
scripts, no remote assets and no network calls.
"""

from __future__ import annotations

import html
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .field_mode import (
    CARD_DISCLAIMER,
    FieldModeError,
    card_plain_text,
    checklist_plain_text,
    emergency_cards,
    field_checklists,
    field_content_freshness,
    get_emergency_card,
)
from .field_reviews import effective_field_reviewed_at
from .security_center import redact_secrets

MAX_CARDS = 20
MAX_CHECKLISTS = 20
MAX_NOTES = 10
MAX_MANUALS = 3
MAX_MANUAL_LINES = 80
DEFAULT_MANUAL_LINES = 25
MAX_TITLE_CHARS = 100
MAX_CONTENTS = MAX_CARDS + MAX_CHECKLISTS + MAX_NOTES + MAX_MANUALS
SECTION_LABELS = {
    "card": "Emergency card",
    "checklist": "Field checklist",
    "note": "Saved note",
    "manual": "Manual excerpt",
}
MAX_TEXT_PER_ITEM = 12_000
MAX_ID_CHARS = 100
MAX_PATH_CHARS = 500
DEFAULT_TITLE = "OffGrid field packet"
_DEFAULT_SELECTION = object()

_ALLOWED_KEYS = frozenset(
    {
        "cards",
        "checklists",
        "note_paths",
        "manual_ids",
        "manual_lines",
        "title",
    }
)
_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z]+ )?PRIVATE KEY-----"
)


class PacketError(ValueError):
    """A field packet request was invalid or pointed at a missing item."""


def _clean_scalar(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise PacketError(f"{field} must be text")
    text = value.strip()
    if not text:
        raise PacketError(f"{field} must contain text")
    if len(text) > limit:
        raise PacketError(f"{field} is too long (maximum {limit} characters)")
    if any((ord(ch) < 32 and ch not in "\n\t") or ord(ch) == 127 for ch in text):
        raise PacketError(f"{field} must not contain control characters")
    return text


def _clean_id_list(value: Any, field: str, limit: int) -> List[str]:
    if not isinstance(value, (list, tuple)):
        raise PacketError(f"{field} must be a list of text items")
    if len(value) > limit:
        raise PacketError(f"{field} has too many items (maximum {limit})")
    out: List[str] = []
    seen = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, str):
            raise PacketError(f"{field} must contain text items")
        text = item.strip()
        if not text:
            raise PacketError(f"{field} must not contain empty items")
        if len(text) > (MAX_PATH_CHARS if field == "note_paths" else MAX_ID_CHARS):
            raise PacketError(f"an item in {field} is too long")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            raise PacketError(f"an item in {field} is not valid")
        if text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _clean_title(value: Any, field: str, limit: int, fallback: str = "") -> str:
    if not isinstance(value, str):
        raise PacketError(f"{field} must be text")
    if any(ord(ch) == 127 for ch in value):
        raise PacketError(f"{field} must not contain control characters")
    text = "".join(ch if (ord(ch) >= 32 or ch == "\t") else " " for ch in value)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    try:
        text = redact_secrets(text, limit)
    except Exception:  # noqa: BLE001 - keep the title bounded even if redaction fails
        text = text[:limit]
    return text or fallback


def _clean_multiline(value: Any, limit: int = MAX_TEXT_PER_ITEM) -> str:
    """Keep line breaks, redact secrets and cap the total length."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _PEM_BLOCK_RE.sub("[redacted private key]", text)
    text = "".join(
        ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in text
    )
    lines: List[str] = []
    used = 0
    for raw_line in text.split("\n"):
        if used >= limit:
            break
        remaining = limit - used
        try:
            clean = redact_secrets(raw_line.rstrip(), min(remaining, 4000))
        except Exception:  # noqa: BLE001 - fall back to bounded plain text
            clean = raw_line.strip()[: min(remaining, 4000)]
        lines.append(clean.rstrip())
        used += len(clean) + 1
    return "\n".join(lines).strip()


def _normalize_packet_title(
    raw_title: Any, *, default_title: Optional[str]
) -> str:
    """Validate and clean a packet title in one place.

    ``default_title=None`` means the caller allows an empty title (saved
    presets use the default packet title when loaded).
    """
    if raw_title is None:
        return default_title if default_title is not None else ""
    if not isinstance(raw_title, str):
        raise PacketError("title must be text")
    stripped = raw_title.strip()
    if not stripped:
        if default_title is None:
            return ""
        raise PacketError("title must contain text")
    if len(stripped) > MAX_TITLE_CHARS:
        raise PacketError(
            f"title is too long (maximum {MAX_TITLE_CHARS} characters)"
        )
    title = _clean_title(raw_title, "title", MAX_TITLE_CHARS, default_title or "")
    if not title:
        if default_title is None:
            return ""
        raise PacketError("title must contain text")
    return title


def normalize_packet_selection(body: Any) -> Dict[str, Any]:
    """Validate explicit packet choices without reading local files."""
    if not isinstance(body, Mapping):
        raise PacketError("packet selection must be an object")
    unknown = sorted(set(body) - _ALLOWED_KEYS)
    if unknown:
        raise PacketError(
            "unknown packet selection field: " + ", ".join(str(item) for item in unknown)
        )
    cards = _clean_id_list(body.get("cards", []), "cards", MAX_CARDS)
    checklists = _clean_id_list(body.get("checklists", []), "checklists", MAX_CHECKLISTS)
    note_paths = _clean_id_list(body.get("note_paths", []), "note_paths", MAX_NOTES)
    manual_ids = _clean_id_list(body.get("manual_ids", []), "manual_ids", MAX_MANUALS)
    manual_lines = body.get("manual_lines", DEFAULT_MANUAL_LINES)
    if isinstance(manual_lines, bool) or not isinstance(manual_lines, int):
        raise PacketError("manual_lines must be a whole number")
    if manual_lines < 1 or manual_lines > MAX_MANUAL_LINES:
        raise PacketError(
            f"manual_lines must be between 1 and {MAX_MANUAL_LINES}"
        )
    title = _normalize_packet_title(body.get("title", ""), default_title=None)
    if not any((cards, checklists, note_paths, manual_ids)):
        raise PacketError("choose at least one card, checklist, note or manual")
    return {
        "title": title,
        "cards": cards,
        "checklists": checklists,
        "note_paths": note_paths,
        "manual_ids": manual_ids,
        "manual_lines": manual_lines,
    }


def validate_packet_selection(app: Any, body: Any) -> Dict[str, Any]:
    """Validate choices and check that every referenced local item exists."""
    selection = normalize_packet_selection(body)
    cards = _collect_cards(app, selection["cards"])
    checklists = _collect_checklists(app, selection["checklists"])
    notes = _collect_notes(app, selection["note_paths"])
    manuals = _collect_manuals(
        app, selection["manual_ids"], selection["manual_lines"]
    )
    if not (cards or checklists or notes or manuals):
        raise PacketError("choose at least one card, checklist, note or manual")
    return selection


def _generated_at(clock: Optional[Callable[[], float]]) -> str:
    try:
        seconds = float(clock()) if callable(clock) else time.time()
    except Exception:  # noqa: BLE001 - an odd clock must not break the packet
        seconds = time.time()
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _root_of(app: Any) -> Any:
    return getattr(app, "root", None)


def _build_section(kind: str, ident: str, title: str, text: str) -> Dict[str, str]:
    return {
        "kind": kind,
        "id": ident,
        "title": _clean_title(title, "title", MAX_TITLE_CHARS + 60, ident or "Field item"),
        "text": _clean_multiline(text),
    }


def _collect_cards(app: Any, raw: Any) -> List[Dict[str, str]]:
    if raw is _DEFAULT_SELECTION:
        ids = [str(card.get("id") or "") for card in emergency_cards()]
        return [
            _build_section("card", ident, get_emergency_card(ident).get("title") or ident, card_plain_text(ident))
            for ident in ids
            if ident
        ]
    requested = _clean_id_list(raw, "cards", MAX_CARDS)
    sections: List[Dict[str, str]] = []
    seen = set()
    for requested_id in requested:
        try:
            card = get_emergency_card(requested_id)
            canonical = str(card.get("id") or requested_id)
            text = card_plain_text(canonical)
        except FieldModeError as exc:
            raise PacketError(str(exc)) from None
        if canonical in seen:
            continue
        seen.add(canonical)
        sections.append(
            _build_section("card", canonical, str(card.get("title") or canonical), text)
        )
    return sections


def _collect_checklists(app: Any, raw: Any) -> List[Dict[str, str]]:
    root = _root_of(app)
    if raw is _DEFAULT_SELECTION:
        items = field_checklists(root)
        requested = [str(item.get("id") or "") for item in items]
    else:
        requested = _clean_id_list(raw, "checklists", MAX_CHECKLISTS)
    known: Dict[str, Dict[str, Any]] = {}
    for item in field_checklists(root):
        ident = str(item.get("id") or "")
        if ident:
            known[ident] = item
    sections: List[Dict[str, str]] = []
    for ident in requested:
        if not ident:
            continue
        item = known.get(ident)
        if item is None:
            raise PacketError("unknown checklist id: " + ident)
        try:
            text = checklist_plain_text(ident, root)
        except FieldModeError as exc:
            raise PacketError(str(exc)) from None
        sections.append(
            _build_section("checklist", ident, str(item.get("title") or ident), text)
        )
    return sections


def _ensure_private_unlocked(app: Any, label: str) -> None:
    lock = getattr(app, "private_lock", None)
    if lock is None:
        return
    checker = getattr(lock, "is_locked", None)
    if not callable(checker):
        raise PacketError(
            "the private lock state could not be checked; unlock private notes and chats "
            f"before adding {label} to a field packet"
        )
    try:
        locked = bool(checker())
    except Exception:  # noqa: BLE001 - a broken lock check must fail closed
        raise PacketError(
            "the private lock state could not be checked; unlock private notes and chats "
            f"before adding {label} to a field packet"
        ) from None
    if locked:
        raise PacketError(
            f"unlock private notes and chats before adding {label} to a field packet"
        )


def _collect_notes(app: Any, raw: Any) -> List[Dict[str, str]]:
    paths = _clean_id_list(raw, "note_paths", MAX_NOTES)
    library = getattr(app, "library", None)
    reader = getattr(library, "read_note", None)
    if not paths:
        return []
    _ensure_private_unlocked(app, "notes")
    if not callable(reader):
        raise PacketError("saved notes are not available on this local service")
    sections: List[Dict[str, str]] = []
    for path in paths:
        try:
            note = reader(path)
        except Exception as exc:  # noqa: BLE001 - convert to a safe packet error
            message = str(exc) or ""
            if "no such note" in message.lower() or "not found" in message.lower():
                raise PacketError(f"no such note: {path}") from None
            raise PacketError("the saved note could not be read") from None
        if not isinstance(note, Mapping):
            raise PacketError("the saved note returned no details")
        clean_path = str(note.get("path") or path)
        sections.append(
            _build_section(
                "note",
                clean_path,
                str(note.get("title") or clean_path),
                str(note.get("text") or ""),
            )
        )
    return sections


def _collect_manuals(app: Any, raw: Any, manual_lines: int) -> List[Dict[str, str]]:
    ids = _clean_id_list(raw, "manual_ids", MAX_MANUALS)
    library = getattr(app, "library", None)
    reader = getattr(library, "read_manual", None)
    if not ids:
        return []
    _ensure_private_unlocked(app, "manuals")
    if not callable(reader):
        raise PacketError("imported manuals are not available on this local service")
    sections: List[Dict[str, str]] = []
    for ident in ids:
        try:
            manual = reader(ident, offset=1, limit=manual_lines)
        except Exception as exc:  # noqa: BLE001 - convert to a safe packet error
            message = str(exc) or ""
            if any(
                token in message.lower()
                for token in ("no manual found", "no such", "not found")
            ):
                raise PacketError(f"no such manual: {ident}") from None
            raise PacketError("the imported manual could not be read") from None
        if not isinstance(manual, Mapping):
            raise PacketError("the imported manual returned no text")
        clean_id = str(manual.get("id") or ident)
        title = str(manual.get("title") or clean_id)
        if manual.get("total_lines") is not None:
            try:
                total = int(manual.get("total_lines"))
            except (TypeError, ValueError):
                total = 0
            if total > manual_lines:
                title = f"{title} (first {manual_lines} of {total} lines)"
        sections.append(
            _build_section("manual", clean_id, title, str(manual.get("text") or ""))
        )
    return sections


def _section_label(kind: Any) -> str:
    return SECTION_LABELS.get(str(kind or ""), "Field item")


def _build_contents(sections: Sequence[Mapping[str, str]]) -> List[Dict[str, str]]:
    """Return a bounded, plain contents list for packet previews."""
    items: List[Dict[str, str]] = []
    for section in sections[:MAX_CONTENTS]:
        kind = str(section.get("kind") or "")
        items.append(
            {
                "kind": kind,
                "label": _section_label(kind),
                "title": _clean_title(
                    section.get("title"), "title", MAX_TITLE_CHARS + 60, "Field item"
                ),
            }
        )
    return items


def _render_html(
    title: str,
    generated_at: str,
    sections: Sequence[Mapping[str, str]],
    contents: Sequence[Mapping[str, str]],
    freshness_note: str = "",
) -> str:
    contents_parts: List[str] = []
    for index, item in enumerate(contents, 1):
        contents_parts.append(
            "      <li>"
            f"<a href=\"#item-{index}\">"
            f"<span class=\"contents-kind\">{html.escape(str(item.get('label') or 'Field item'))}</span>"
            f"<span class=\"contents-title\">{html.escape(str(item.get('title') or ''))}</span>"
            "</a></li>"
        )
    contents_html = (
        "    <nav class=\"contents\" aria-label=\"Contents\">\n"
        "      <h2 class=\"contents-heading\">Contents</h2>\n"
        f"      <p class=\"contents-total\">{len(sections)} section"
        + ("" if len(sections) == 1 else "s")
        + "</p>\n"
        "      <ol class=\"contents-list\">\n"
        + "\n".join(contents_parts)
        + "\n      </ol>\n"
        "    </nav>\n"
    )
    body_parts: List[str] = []
    for index, section in enumerate(sections, 1):
        kind = str(section.get("kind") or "")
        label = _section_label(kind)
        body_parts.append(
            f"    <section class=\"item\" id=\"item-{index}\">\n"
            f"      <p class=\"kind\">{index}. {html.escape(label)}</p>\n"
            f"      <h2>{html.escape(str(section.get('title') or ''))}</h2>\n"
            f"      <pre>{html.escape(str(section.get('text') or ''))}</pre>\n"
            "    </section>"
        )
    meta = f"Generated locally {html.escape(generated_at)} · {len(sections)} section" + (
        "" if len(sections) == 1 else "s"
    )
    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "  <meta charset=\"utf-8\">\n"
        "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"  <title>{html.escape(title)}</title>\n"
        "  <style>\n"
        "    :root { color-scheme: light; }\n"
        "    * { box-sizing: border-box; }\n"
        "    body { margin: 0; padding: 24px; background: #fff; color: #111; "
        "font: 12pt/1.45 Georgia, \"Times New Roman\", serif; }\n"
        "    main { max-width: 820px; margin: 0 auto; }\n"
        "    header { border-bottom: 3px solid #111; margin-bottom: 18px; padding-bottom: 10px; }\n"
        "    .eyebrow { margin: 0 0 4px; font: 700 9pt/1.2 Arial, sans-serif; "
        "letter-spacing: 0.12em; text-transform: uppercase; }\n"
        "    h1 { margin: 0 0 6px; font-size: 24pt; line-height: 1.1; }\n"
        "    .meta { margin: 0; color: #444; font: 9pt/1.3 Arial, sans-serif; }\n"
        "    .contents { border: 1px solid #777; margin: 0 0 18px; padding: 12px 14px; }\n"
        "    .contents-heading { margin: 0 0 2px; font-size: 14pt; line-height: 1.2; }\n"
        "    .contents-total { margin: 0 0 8px; color: #444; font: 9pt/1.3 Arial, sans-serif; }\n"
        "    .contents-list { margin: 0; padding-left: 20px; }\n"
        "    .contents-list li { margin: 0 0 4px; }\n"
        "    .contents-list a { color: inherit; text-decoration: none; }\n"
        "    .contents-kind { display: inline-block; margin-right: 8px; color: #333; "
        "font: 700 8pt/1.2 Arial, sans-serif; letter-spacing: 0.06em; text-transform: uppercase; }\n"
        "    .contents-title { font-weight: 700; }\n"
        "    .item { break-inside: avoid; page-break-inside: avoid; margin: 0 0 18px; }\n"
        "    .kind { margin: 0 0 2px; color: #333; font: 700 8.5pt/1.2 Arial, sans-serif; "
        "letter-spacing: 0.08em; text-transform: uppercase; }\n"
        "    h2 { margin: 0 0 7px; font-size: 16pt; line-height: 1.2; }\n"
        "    pre { margin: 0; padding: 0; white-space: pre-wrap; overflow-wrap: anywhere; "
        "font: inherit; }\n"
        "    footer { border-top: 1px solid #777; margin-top: 22px; padding-top: 9px; "
        "color: #333; font: 8.5pt/1.4 Arial, sans-serif; }\n"
        "    footer p { margin: 0 0 4px; }\n"
        "    @media print {\n"
        "      @page { margin: 14mm; }\n"
        "      body { padding: 0; background: #fff; color: #000; font-size: 11pt; }\n"
        "      main { max-width: none; }\n"
        "      header { break-after: avoid; page-break-after: avoid; }\n"
        "      .contents { border-color: #000; }\n"
        "      .contents a { color: #000; }\n"
        "      .item { break-before: page; page-break-before: always; "
        "break-inside: avoid; page-break-inside: avoid; }\n"
        "      .item > h2 { break-after: avoid; page-break-after: avoid; }\n"
        "    }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        "  <main>\n"
        "    <header>\n"
        "      <p class=\"eyebrow\">OffGrid field packet</p>\n"
        f"      <h1>{html.escape(title)}</h1>\n"
        f"      <p class=\"meta\">{meta}</p>\n"
        + (f"      <p class=\"meta freshness\">{html.escape(freshness_note)}</p>\n" if freshness_note else "")
        + "    </header>\n"
        + contents_html
        + "\n".join(body_parts)
        + "\n    <footer>\n"
        f"      <p>{html.escape(CARD_DISCLAIMER)}</p>\n"
        "      <p>Generated on this computer from local OffGrid data. "
        "Check official sources and local emergency services for important decisions.</p>\n"
        "    </footer>\n"
        "  </main>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_markdown(
    title: str,
    generated_at: str,
    sections: Sequence[Mapping[str, str]],
    contents: Sequence[Mapping[str, str]],
    freshness_note: str = "",
) -> str:
    lines = [
        f"# {title}",
        "",
        f"_Generated locally {generated_at} · {len(sections)} section"
        + ("" if len(sections) == 1 else "s")
        + "_",
        "",
    ]
    if freshness_note:
        lines.extend([f"_{freshness_note}_", ""])
    lines.extend([
        "## Contents",
        "",
    ])
    for number, item in enumerate(contents, 1):
        lines.append(
            f"{number}. {item.get('label') or 'Field item'}: {item.get('title') or ''}"
        )
    lines.append("")
    for section in sections:
        label = _section_label(section.get("kind"))
        lines.append(f"## {label}: {section.get('title') or ''}")
        lines.append("")
        lines.append(str(section.get("text") or ""))
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(CARD_DISCLAIMER)
    lines.append("")
    lines.append(
        "Generated on this computer from local OffGrid data. Check official sources "
        "and local emergency services for important decisions."
    )
    return "\n".join(lines).strip() + "\n"


def _render_text(
    title: str,
    generated_at: str,
    sections: Sequence[Mapping[str, str]],
    contents: Sequence[Mapping[str, str]],
    freshness_note: str = "",
) -> str:
    lines = [
        title,
        "=" * max(8, min(len(title), 72)),
        f"Generated locally: {generated_at}",
    ]
    if freshness_note:
        lines.append(freshness_note)
    lines.extend([
        "",
        "CONTENTS",
        "-" * 8,
    ])
    for number, item in enumerate(contents, 1):
        lines.append(
            f"{number}. {item.get('label') or 'Field item'}: {item.get('title') or ''}"
        )
    lines.append("")
    for section in sections:
        label = _section_label(section.get("kind")).upper()
        heading = f"[{label}] {section.get('title') or ''}"
        lines.append(heading)
        lines.append("-" * max(8, min(len(heading), 72)))
        lines.append("")
        lines.append(str(section.get("text") or ""))
        lines.append("")
        lines.append("")
    lines.append(CARD_DISCLAIMER)
    lines.append(
        "Generated on this computer from local OffGrid data. Check official sources "
        "and local emergency services for important decisions."
    )
    return "\n".join(lines).strip() + "\n"


def build_field_packet(
    app: Any,
    body: Mapping[str, Any],
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Build one printable field packet from local selected items."""
    if not isinstance(body, Mapping):
        raise PacketError("field packet request must be an object")
    unknown = sorted(set(body) - _ALLOWED_KEYS)
    if unknown:
        raise PacketError("unknown field packet field: " + ", ".join(str(item) for item in unknown))

    title = _normalize_packet_title(
        body.get("title"), default_title=DEFAULT_TITLE
    )

    raw_lines = body.get("manual_lines", DEFAULT_MANUAL_LINES)
    if isinstance(raw_lines, bool) or not isinstance(raw_lines, int):
        raise PacketError("manual_lines must be a whole number")
    if raw_lines < 1 or raw_lines > MAX_MANUAL_LINES:
        raise PacketError(
            f"manual_lines must be between 1 and {MAX_MANUAL_LINES}"
        )

    cards = _collect_cards(
        app, body["cards"] if "cards" in body else _DEFAULT_SELECTION
    )
    checklists = _collect_checklists(
        app, body["checklists"] if "checklists" in body else _DEFAULT_SELECTION
    )
    notes = _collect_notes(app, body.get("note_paths") if "note_paths" in body else [])
    manuals = _collect_manuals(
        app, body.get("manual_ids") if "manual_ids" in body else [], raw_lines
    )
    sections = cards + checklists + notes + manuals
    if not sections:
        raise PacketError("choose at least one card, checklist, note or manual")

    generated_at = _generated_at(clock)
    counts = {
        "cards": len(cards),
        "checklists": len(checklists),
        "notes": len(notes),
        "manuals": len(manuals),
        "sections": len(sections),
    }
    contents = _build_contents(sections)
    freshness = field_content_freshness(
        clock, effective_field_reviewed_at(getattr(app, "root", None))
    )
    freshness_note = str(freshness.get("message") or "").strip()
    if freshness.get("stale"):
        freshness_note = "STALE FIELD GUIDANCE. " + freshness_note
    return {
        "ok": True,
        "title": title,
        "generated_at": generated_at,
        "freshness": freshness,
        "counts": counts,
        "contents": {"total": len(sections), "items": contents},
        "sections": sections,
        "html": _render_html(title, generated_at, sections, contents, freshness_note),
        "markdown": _render_markdown(title, generated_at, sections, contents, freshness_note),
        "text": _render_text(title, generated_at, sections, contents, freshness_note),
    }
