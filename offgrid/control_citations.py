"""Local source citations for Command Center chat.

The helper looks in the user's own notes, imported manuals and curated field
cards/checklists.  It never uses the network and only returns short snippets
plus a bounded context block for the local model prompt.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Dict, List, Tuple

MAX_SOURCES = 3
MAX_SNIPPET_CHARS = 180
MAX_CONTEXT_CHARS = 1800
MAX_QUERY_CHARS = 300
MAX_NOTE_SCAN = 60

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "you", "your", "with", "that", "this", "what",
        "how", "why", "when", "where", "which", "from", "have", "has", "was",
        "were", "are", "can", "could", "should", "would", "about", "into",
        "please", "tell", "explain", "show", "give", "make", "need", "want",
        "use", "using", "safe", "safely", "does", "did", "not", "but", "all",
        "any", "one", "two", "more", "most", "some", "then", "than", "them",
        "they", "their", "there", "here", "also", "just", "like", "know",
    }
)
_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


def _clean(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    return text[:limit].strip()


def _terms(text: Any) -> List[str]:
    raw = str(text or "").casefold()
    seen = set()
    terms: List[str] = []
    for token in _TOKEN_RE.findall(raw):
        if token in _STOPWORDS or token in seen:
            continue
        seen.add(token)
        terms.append(token)
        if len(terms) >= 12:
            break
    return terms


def _score(terms: List[str], title: str, text: str) -> Tuple[int, str]:
    if not terms:
        return 0, ""
    title_l = title.casefold()
    text_l = text.casefold()
    score = 0
    matched = ""
    for term in terms:
        in_title = term in title_l
        in_text = term in text_l
        if not in_title and not in_text:
            continue
        score += (3 if in_title else 0) + (2 if in_text else 1)
        if not matched:
            matched = term
    return score, matched


def _snippet(text: str, term: str) -> str:
    clean = _clean(text, 4000)
    if not clean:
        return ""
    if len(clean) <= MAX_SNIPPET_CHARS:
        return clean
    position = clean.casefold().find(term.casefold()) if term else -1
    if position < 0:
        return clean[: MAX_SNIPPET_CHARS - 3].rstrip() + "..."
    start = max(0, position - 60)
    end = min(len(clean), start + MAX_SNIPPET_CHARS - 6)
    piece = clean[start:end].strip()
    if start > 0:
        piece = "..." + piece
    if end < len(clean):
        piece = piece + "..."
    return piece[:MAX_SNIPPET_CHARS]


def _notes_sources(app: Any, terms: List[str]) -> List[Tuple[int, Dict[str, Any]]]:
    library = getattr(app, "library", None)
    lister = getattr(library, "list_notes", None)
    reader = getattr(library, "read_note", None)
    if not callable(lister):
        return []
    try:
        notes = lister()
    except Exception:  # noqa: BLE001 - citations are optional
        return []
    found: List[Tuple[int, Dict[str, Any]]] = []
    for note in (notes if isinstance(notes, list) else [])[:MAX_NOTE_SCAN]:
        if not isinstance(note, Mapping):
            continue
        title = _clean(note.get("title"), 100) or "Saved note"
        path = str(note.get("path") or "").strip()
        preview = _clean(note.get("preview"), 400)
        score, matched = _score(terms, title, preview)
        text = ""
        if score and callable(reader) and path:
            try:
                full = reader(path)
                if isinstance(full, Mapping):
                    text = str(full.get("text") or "")
            except Exception:  # noqa: BLE001 - keep the preview hit
                text = ""
            full_score, full_match = _score(terms, title, text)
            if full_score >= score:
                score = full_score
                matched = full_match or matched
        if score <= 0:
            continue
        source = {
            "kind": "note",
            "id": path,
            "title": title,
            "path": path,
            "locator": "Saved note",
            "snippet": _snippet(text or preview, matched),
            "action": "note",
        }
        found.append((score + 1, source))
    return found


def _manual_sources(app: Any, query: str, terms: List[str]) -> List[Tuple[int, Dict[str, Any]]]:
    library = getattr(app, "library", None)
    searcher = getattr(library, "search_manuals", None)
    if not callable(searcher):
        return []
    try:
        hits = searcher(query, limit=4)
    except Exception:  # noqa: BLE001 - citations are optional
        return []
    found: List[Tuple[int, Dict[str, Any]]] = []
    for hit in hits if isinstance(hits, list) else []:
        if not isinstance(hit, Mapping):
            continue
        title = _clean(hit.get("title"), 120) or "Imported manual"
        citation = _clean(hit.get("citation"), 100)
        snippet = _clean(hit.get("snippet"), MAX_SNIPPET_CHARS)
        score, _matched = _score(terms, title + " " + citation, snippet)
        score = max(score, 2)
        source = {
            "kind": "manual",
            "id": str(hit.get("id") or ""),
            "title": title,
            "locator": citation or "Imported manual",
            "snippet": snippet,
            "line": hit.get("line"),
            "page": hit.get("page"),
            "action": "manual",
        }
        found.append((score, source))
    return found


def _field_sources(app: Any, terms: List[str]) -> List[Tuple[int, Dict[str, Any]]]:
    from .field_mode import (
        card_plain_text,
        checklist_plain_text,
        emergency_cards,
        field_checklists,
    )

    root = getattr(app, "root", None)
    found: List[Tuple[int, Dict[str, Any]]] = []
    for card in emergency_cards():
        ident = str(card.get("id") or "")
        title = _clean(card.get("title"), 100)
        try:
            text = card_plain_text(ident)
        except Exception:  # noqa: BLE001
            text = str(card.get("intro") or "")
        score, matched = _score(terms, title, text)
        if score <= 0:
            continue
        found.append(
            (
                score,
                {
                    "kind": "field_card",
                    "id": ident,
                    "title": title,
                    "locator": "Field emergency card",
                    "snippet": _snippet(text, matched),
                    "action": "field_card",
                    "card_id": ident,
                },
            )
        )
    try:
        checklists = field_checklists(root)
    except Exception:  # noqa: BLE001
        checklists = []
    for item in checklists if isinstance(checklists, list) else []:
        if not isinstance(item, Mapping):
            continue
        ident = str(item.get("id") or "")
        title = _clean(item.get("title"), 100)
        try:
            text = checklist_plain_text(ident, root)
        except Exception:  # noqa: BLE001
            text = str(item.get("summary") or "")
        score, matched = _score(terms, title, text)
        if score <= 0:
            continue
        found.append(
            (
                score,
                {
                    "kind": "field_checklist",
                    "id": ident,
                    "title": title,
                    "locator": "Field checklist",
                    "snippet": _snippet(text, matched),
                    "action": "field_checklist",
                    "checklist_id": ident,
                },
            )
        )
    return found


def build_chat_sources(app: Any, query: Any) -> List[Dict[str, Any]]:
    """Return up to three local sources that match the last user message."""
    text = _clean(query, MAX_QUERY_CHARS)
    terms = _terms(text)
    if not text or not terms:
        return []
    candidates: List[Tuple[int, Dict[str, Any]]] = []
    candidates.extend(_notes_sources(app, terms))
    candidates.extend(_manual_sources(app, text, terms))
    candidates.extend(_field_sources(app, terms))
    candidates.sort(key=lambda pair: (-pair[0], str(pair[1].get("title") or "").casefold()))
    sources: List[Dict[str, Any]] = []
    seen = set()
    for _score_value, source in candidates:
        key = (str(source.get("kind") or ""), str(source.get("id") or ""))
        if key in seen:
            continue
        seen.add(key)
        sources.append(source)
        if len(sources) >= MAX_SOURCES:
            break
    return sources


def chat_source_context(sources: List[Dict[str, Any]]) -> str:
    """Build a short, bounded system-note text from local sources."""
    lines = [
        "Local sources are available on this computer. Use them when they are relevant, "
        "and refer to them as [1], [2], [3] in the same order. If they do not answer "
        "the question, say what is missing. Do not invent quotes or page numbers."
    ]
    used = 0
    for index, source in enumerate(sources[:MAX_SOURCES], 1):
        title = _clean(source.get("title"), 100)
        locator = _clean(source.get("locator"), 80)
        snippet = _clean(source.get("snippet"), MAX_SNIPPET_CHARS)
        block = f"[{index}] {title}" + (f" ({locator})" if locator else "") + ": " + snippet
        if used + len(block) + 1 > MAX_CONTEXT_CHARS:
            break
        lines.append(block)
        used += len(block) + 1
    return "\n".join(lines)


__all__ = ["build_chat_sources", "chat_source_context", "MAX_SOURCES"]
