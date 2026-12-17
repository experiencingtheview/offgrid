"""Verifiable source lookup for questionable learned lessons.

The lookup is offline by default: when an offline library is supplied, its
local copies are searched and cited with their file path, collection and
license. Online lookups (English Wikipedia, Crossref and, for health topics,
PubMed) happen only when ``online=True``. Online queries send only keywords
derived from the lesson text; no tokens, paths or local configuration leave the
machine.

Every citation carries a stable identifier, a URL or local locator, a short
excerpt, and a ``why`` string that explains why the source is verifiable and
why it matched the query. A keyword match is a lead for human review, not a
verdict that the source supports the claim.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html import unescape
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

SOURCE_LIBRARY = "library"
SOURCE_WIKIPEDIA = "wikipedia"
SOURCE_CROSSREF = "crossref"
SOURCE_PUBMED = "pubmed"

USER_AGENT = "OffGrid-lesson-research/0.1 (+https://github.com/experiencingtheview/offgrid)"
DEFAULT_TIMEOUT = 8.0
MAX_BODY_BYTES = 512 * 1024
MAX_QUERY_TERMS = 12
MAX_QUERY_CHARS = 200
MAX_CITATIONS = 6
MAX_TITLE_CHARS = 240
MAX_EXCERPT_CHARS = 320

MATCH_NOTE = "Matching key terms is not proof that the source supports the claim."

_TOKEN = re.compile(r"[a-z0-9_]{3,}")
_HTML_TAGS = re.compile(r"<[^>]+>")
_SECRETISH_TOKEN = re.compile(r"^(?:[a-f0-9]{16,}|[A-Za-z0-9_+/=-]{24,})$")

_STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because
    been before being below between both but by can cannot could did do does doing
    down during each few for from further had has have having he her here hers
    herself him himself his how i if in into is it its itself just me more most my
    myself no nor not now of off on once only or other our ours ourselves out over
    own same she should so some such than that the their theirs them themselves then
    there these they this those through to too under until up use used using very
    was we were what when where which while who whom why will with would you your
    yours yourself yourselves always never
    """.split()
)

_HEALTH_WORDS = frozenset(
    """
    health medical medicine medication medications drug drugs dose doses dosage
    antibiotic antibiotics infection infections infected wound wounds bleeding bleed
    fever dehydration poison poisoning venom bleach disinfect disinfectant
    disinfecting purify purifier purification contamination contaminated symptom
    symptoms disease illness injury injuries burn burns vaccine virus bacteria
    bacterial cure cures curing first aid oxygen
    """.split()
)

_HEALTH_PHRASES = ("first aid", "carbon monoxide", "drinking water")

_SOURCE_ORDER = (
    SOURCE_LIBRARY,
    SOURCE_PUBMED,
    SOURCE_CROSSREF,
    SOURCE_WIKIPEDIA,
)


@dataclass
class Citation:
    """One verifiable source that matched a lesson's query terms."""

    source: str
    title: str
    url: str = ""
    identifier: str = ""
    publisher: str = ""
    year: str = ""
    retrieved: float = 0.0
    why: str = ""
    excerpt: str = ""
    matched: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "identifier": self.identifier,
            "publisher": self.publisher,
            "year": self.year,
            "retrieved": float(self.retrieved),
            "why": self.why,
            "excerpt": self.excerpt,
            "matched": self.matched,
        }

    def line(self) -> str:
        head = f"[{self.source}] {self.title}"
        if self.year:
            head += f" ({self.year})"
        target = self.url or self.identifier
        if target:
            head += f" - {target}"
        return head

    def lines(self) -> List[str]:
        out = [self.line()]
        if self.identifier and self.identifier != self.url:
            out.append(f"    id: {self.identifier}")
        if self.publisher:
            out.append(f"    publisher: {self.publisher}")
        if self.why:
            out.append(f"    why: {self.why}")
        if self.excerpt:
            out.append(f"    excerpt: {self.excerpt}")
        return out


@dataclass
class ResearchResult:
    """Citations and lookup notes for one lesson."""

    citations: List[Citation] = field(default_factory=list)
    queries: List[str] = field(default_factory=list)
    online: bool = False
    errors: List[str] = field(default_factory=list)
    sources_tried: List[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.citations)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "citations": [item.as_dict() for item in self.citations],
            "queries": list(self.queries),
            "online": bool(self.online),
            "errors": list(self.errors),
            "sources_tried": list(self.sources_tried),
        }

    def lines(self) -> List[str]:
        out: List[str] = []
        for citation in self.citations:
            out.extend(citation.lines())
        if not self.citations:
            out.append("no matching sources found")
        for error in self.errors:
            out.append(f"  source error: {error}")
        return out


def _clean(value: Any, max_chars: int) -> str:
    if value is None:
        return ""
    text = str(value)
    text = _HTML_TAGS.sub(" ", text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if max_chars > 0 and len(text) > max_chars:
        if max_chars > 1:
            text = text[: max_chars - 1].rstrip() + "\u2026"
        else:
            text = text[:max_chars]
    return text


def _error_text(exc: BaseException) -> str:
    detail = re.sub(r"\s+", " ", str(exc) or "").strip()
    if not detail:
        detail = exc.__class__.__name__
    return detail[:200]


def _query_terms(text: str) -> List[str]:
    """Safe search keywords derived from the lesson text, in order."""
    out: List[str] = []
    seen = set()
    for word in _TOKEN.findall((text or "").lower()):
        if word in _STOPWORDS:
            continue
        if len(word) > 24 or _SECRETISH_TOKEN.match(word):
            continue
        if word in seen:
            continue
        seen.add(word)
        out.append(word)
        if len(out) >= MAX_QUERY_TERMS:
            break
    return out


def _query_string(terms: Sequence[str]) -> str:
    chosen: List[str] = []
    total = 0
    for term in terms[:MAX_QUERY_TERMS]:
        extra = len(term) + (1 if chosen else 0)
        if total + extra > MAX_QUERY_CHARS:
            break
        chosen.append(term)
        total += extra
    return " ".join(chosen)


def _topic_set(topics: Any) -> set:
    if isinstance(topics, str):
        return {topics.strip().lower()} if topics.strip() else set()
    try:
        return {str(item).strip().lower() for item in (topics or ()) if str(item).strip()}
    except TypeError:
        return set()


def _is_health(text: str, topics: Any) -> bool:
    if _topic_set(topics) & {"health", "medical", "medicine"}:
        return True
    lowered = (text or "").lower()
    words = set(re.findall(r"[a-z]+", lowered))
    if words & _HEALTH_WORDS:
        return True
    return any(phrase in lowered for phrase in _HEALTH_PHRASES)


def _parse_library_hit(hit: str) -> Tuple[str, str, str]:
    """Split the shapes returned by ``Library.search`` defensively."""
    text = hit.strip()
    match = re.match(
        r"^(?P<path>.+?)\s+\((?P<title>[^()]*)\)(?::\s*(?P<rest>.*))?$", text
    )
    if match:
        path = match.group("path").strip()
        title = match.group("title").strip()
        rest = (match.group("rest") or "").strip()
    else:
        # Line-level citation: "relative/path:line: snippet".
        parts = text.split(":", 1)
        if len(parts) == 2:
            path = parts[0].strip()
            title = ""
            rest = parts[1].strip()
        else:
            path = ""
            title = ""
            rest = ""
    rest = re.sub(r"\s*\[[^\[\]]*\]\s*$", "", rest).strip()
    return path, title, rest


def _entry_for_path(
    entries: Dict[str, Dict[str, Any]], path: str
) -> Optional[Dict[str, Any]]:
    if path in entries:
        return entries[path]
    for key, item in entries.items():
        if key.endswith("/" + path) or path.endswith("/" + key):
            return item
    base = path.rsplit("/", 1)[-1]
    for key, item in entries.items():
        if key.rsplit("/", 1)[-1] == base and base:
            return item
    return None


def _default_fetch_json(url: str, timeout: float) -> Any:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("only https source URLs are allowed")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=max(0.1, float(timeout))
        ) as response:
            final = response.geturl()
            if urllib.parse.urlparse(final).scheme != "https":
                raise ValueError("source redirected to a non-HTTPS URL")
            raw = response.read(MAX_BODY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"unreachable ({getattr(exc, 'reason', exc)})") from None
    except OSError as exc:
        raise RuntimeError(f"network error ({_error_text(exc)})") from None
    if len(raw) > MAX_BODY_BYTES:
        raise ValueError("source response was too large")
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        raise ValueError("source answer was not JSON") from None


class LessonResearcher:
    """Find offline and, when enabled, online sources for one lesson."""

    def __init__(
        self,
        library: Any = None,
        online: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
        fetcher: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.library = library
        self.online = bool(online)
        try:
            self.timeout = max(0.1, float(timeout))
        except (TypeError, ValueError):
            self.timeout = DEFAULT_TIMEOUT
        self.fetcher = fetcher

    def _fetch(self, url: str) -> Any:
        if self.fetcher is not None:
            return self.fetcher(url)
        return _default_fetch_json(url, self.timeout)

    # -- offline library ---------------------------------------------------
    def _library_citations(
        self, query: str, now: float, result: ResearchResult
    ) -> List[Citation]:
        library = self.library
        if library is None:
            return []
        entries: Dict[str, Dict[str, Any]] = {}
        try:
            downloaded = library.downloaded() if callable(getattr(library, "downloaded", None)) else []
            if (
                downloaded is not None
                and hasattr(downloaded, "__iter__")
                and not isinstance(downloaded, (str, bytes, dict))
            ):
                for item in downloaded:
                    if isinstance(item, dict):
                        path = str(item.get("path") or "").strip()
                        if path:
                            entries[path] = item
        except Exception as exc:
            result.errors.append(f"library metadata: {_error_text(exc)}")
        search = getattr(library, "search", None)
        if not callable(search):
            return []
        hits = search(query, limit=3)
        if not isinstance(hits, (list, tuple)):
            return []
        citations: List[Citation] = []
        for raw in list(hits)[:3]:
            if not isinstance(raw, str) or not raw.strip():
                continue
            path, parsed_title, excerpt = _parse_library_hit(raw)
            if not path:
                continue
            meta = _entry_for_path(entries, path) or {}
            title = (
                _clean(meta.get("title"), MAX_TITLE_CHARS)
                or _clean(parsed_title, MAX_TITLE_CHARS)
                or _clean(path, MAX_TITLE_CHARS)
            )
            collection = _clean(meta.get("collection"), 120)
            license_name = _clean(meta.get("license"), 80)
            if not excerpt:
                excerpt = _clean(meta.get("head"), MAX_EXCERPT_CHARS) or title
            why_parts = ["Local copy in the offline library"]
            if collection:
                why_parts.append(f"collection: {collection}")
            if license_name:
                why_parts.append(f"license: {license_name}")
            why = (
                "; ".join(why_parts)
                + f". Matched the query terms '{query}'. Open {path} and check it directly. "
                + MATCH_NOTE
            )
            citations.append(
                Citation(
                    source=SOURCE_LIBRARY,
                    title=title,
                    url="",
                    identifier=f"library:{path}",
                    publisher=collection or title,
                    year="",
                    retrieved=now,
                    why=why,
                    excerpt=_clean(excerpt, MAX_EXCERPT_CHARS),
                    matched=query,
                )
            )
        return citations

    # -- online sources ----------------------------------------------------
    def _wikipedia(self, query: str, now: float) -> List[Citation]:
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": 2,
                "srnamespace": 0,
                "srprop": "snippet|timestamp",
                "format": "json",
                "utf8": 1,
            }
        )
        data = self._fetch("https://en.wikipedia.org/w/api.php?" + params)
        if not isinstance(data, dict):
            return []
        query_obj = data.get("query")
        if not isinstance(query_obj, dict):
            return []
        search = query_obj.get("search")
        if not isinstance(search, list):
            return []
        out: List[Citation] = []
        for item in search[:2]:
            if not isinstance(item, dict):
                continue
            title = _clean(item.get("title"), MAX_TITLE_CHARS)
            if not title:
                continue
            pageid = str(item.get("pageid") or "").strip()
            identifier = (
                f"wikipedia:{pageid}"
                if pageid
                else f"wikipedia:{title.replace(' ', '_')}"
            )
            slug = urllib.parse.quote(
                title.replace(" ", "_"), safe="()_,!$&'()*+,;=:@-._~"
            )
            snippet = _clean(item.get("snippet"), MAX_EXCERPT_CHARS)
            why = (
                "Community-edited encyclopedia article matched on the query terms "
                f"'{query}'; use it as a starting point and check its cited references. "
                + MATCH_NOTE
            )
            out.append(
                Citation(
                    source=SOURCE_WIKIPEDIA,
                    title=title,
                    url="https://en.wikipedia.org/wiki/" + slug,
                    identifier=identifier,
                    publisher="Wikipedia",
                    year="",
                    retrieved=now,
                    why=why,
                    excerpt=snippet,
                    matched=query,
                )
            )
        return out

    def _crossref(self, query: str, now: float) -> List[Citation]:
        params = urllib.parse.urlencode(
            {
                "query.bibliographic": query,
                "rows": 2,
                "select": "DOI,title,author,issued,container-title,publisher,URL",
            }
        )
        data = self._fetch("https://api.crossref.org/works?" + params)
        if not isinstance(data, dict):
            return []
        message = data.get("message")
        if not isinstance(message, dict):
            return []
        items = message.get("items")
        if not isinstance(items, list):
            return []
        out: List[Citation] = []
        for item in items[:2]:
            if not isinstance(item, dict):
                continue
            doi = str(item.get("DOI") or "").strip()
            if doi.lower().startswith("https://doi.org/"):
                doi = doi.split("doi.org/", 1)[1]
            raw_title = item.get("title")
            if isinstance(raw_title, list):
                title = _clean(
                    " ".join(str(part) for part in raw_title if part),
                    MAX_TITLE_CHARS,
                )
            else:
                title = _clean(raw_title, MAX_TITLE_CHARS)
            if not title:
                continue
            url = f"https://doi.org/{doi}" if doi else ""
            if not url:
                fallback = str(item.get("URL") or "").strip()
                if fallback.startswith("https://"):
                    url = fallback
            if not url:
                continue
            identifier = f"doi:{doi}" if doi else f"crossref:{url}"
            raw_container = item.get("container-title")
            if isinstance(raw_container, list):
                container = _clean(
                    " ".join(str(part) for part in raw_container if part), 160
                )
            else:
                container = _clean(raw_container, 160)
            publisher = (
                _clean(item.get("publisher"), 120) or container or "Crossref"
            )
            year = ""
            issued = item.get("issued")
            if isinstance(issued, dict):
                date_parts = issued.get("date-parts")
                if (
                    isinstance(date_parts, list)
                    and date_parts
                    and isinstance(date_parts[0], list)
                    and date_parts[0]
                ):
                    year = _clean(date_parts[0][0], 12)
            authors_text = ""
            authors = item.get("author")
            if isinstance(authors, list):
                names: List[str] = []
                for author in authors[:3]:
                    if not isinstance(author, dict):
                        continue
                    given = str(author.get("given") or "").strip()
                    family = str(author.get("family") or "").strip()
                    name = (
                        " ".join(part for part in (given, family) if part)
                        or str(author.get("name") or "").strip()
                    )
                    if name:
                        names.append(_clean(name, 120))
                if names:
                    authors_text = ", ".join(names) + (
                        " et al." if len(authors) > 3 else ""
                    )
            excerpt_parts = [
                part for part in (authors_text, container, year) if part
            ]
            excerpt = _clean(
                "; ".join(excerpt_parts) or publisher, MAX_EXCERPT_CHARS
            )
            why = (
                "Crossref-indexed scholarly metadata record"
                + (f" with DOI {doi}" if doi else "")
                + f", matched on the query terms '{query}'; check the record and full text. "
                + MATCH_NOTE
            )
            out.append(
                Citation(
                    source=SOURCE_CROSSREF,
                    title=title,
                    url=url,
                    identifier=identifier,
                    publisher=publisher,
                    year=year,
                    retrieved=now,
                    why=why,
                    excerpt=excerpt,
                    matched=query,
                )
            )
        return out

    def _pubmed(self, query: str, now: float) -> List[Citation]:
        search_params = urllib.parse.urlencode(
            {
                "db": "pubmed",
                "term": query,
                "retmode": "json",
                "retmax": 2,
                "sort": "relevance",
                "tool": "offgrid",
            }
        )
        search_data = self._fetch(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?"
            + search_params
        )
        if not isinstance(search_data, dict):
            return []
        esearch = search_data.get("esearchresult")
        ids: List[str] = []
        if isinstance(esearch, dict):
            idlist = esearch.get("idlist")
            if isinstance(idlist, list):
                ids = [
                    str(uid).strip() for uid in idlist if str(uid).strip()
                ][:2]
        if not ids:
            return []
        summary_params = urllib.parse.urlencode(
            {
                "db": "pubmed",
                "id": ",".join(ids),
                "retmode": "json",
                "tool": "offgrid",
            }
        )
        summary_data = self._fetch(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?"
            + summary_params
        )
        if not isinstance(summary_data, dict):
            return []
        summary = summary_data.get("result")
        if not isinstance(summary, dict):
            return []
        summary_uids = summary.get("uids")
        if isinstance(summary_uids, list) and summary_uids:
            ordered = [
                str(uid).strip() for uid in summary_uids if str(uid).strip()
            ][:2]
            if ordered:
                ids = ordered
        out: List[Citation] = []
        for uid in ids:
            item = summary.get(uid)
            if not isinstance(item, dict):
                continue
            title = _clean(item.get("title"), MAX_TITLE_CHARS)
            if not title:
                continue
            year_match = re.search(
                r"\b(?:1[89]\d{2}|20\d{2})\b", str(item.get("pubdate") or "")
            )
            year = year_match.group(0) if year_match else _clean(item.get("pubdate"), 16)
            journal = _clean(item.get("source"), 120) or "PubMed (NLM)"
            authors_text = ""
            authors = item.get("authors")
            if isinstance(authors, list):
                names: List[str] = []
                for author in authors[:3]:
                    if not isinstance(author, dict):
                        continue
                    name = _clean(author.get("name"), 120)
                    if name:
                        names.append(name)
                if names:
                    authors_text = ", ".join(names) + (
                        " et al." if len(authors) > 3 else ""
                    )
            excerpt = _clean(
                "; ".join(part for part in (authors_text, journal, year) if part),
                MAX_EXCERPT_CHARS,
            )
            why = (
                "PubMed/MEDLINE citation indexed by NIH NLM, matched on the query "
                f"terms '{query}'; check the abstract and full text; matching key "
                "terms is not a verdict. " + MATCH_NOTE
            )
            out.append(
                Citation(
                    source=SOURCE_PUBMED,
                    title=title,
                    url=f"https://pubmed.ncbi.nlm.nih.gov/{uid}/",
                    identifier=f"pmid:{uid}",
                    publisher=journal,
                    year=year,
                    retrieved=now,
                    why=why,
                    excerpt=excerpt,
                    matched=query,
                )
            )
        return out

    # -- entry point -------------------------------------------------------
    def research(
        self, text: str, kind: str = "", topics: Any = ()
    ) -> ResearchResult:
        del kind  # kept for a stable caller interface
        now = time.time()
        query = _query_string(_query_terms(text))
        result = ResearchResult(
            citations=[],
            queries=[query] if query else [],
            online=self.online,
            errors=[],
            sources_tried=[],
        )
        if not query:
            return result

        groups: Dict[str, List[Citation]] = {name: [] for name in _SOURCE_ORDER}

        def attempt(source: str, lookup: Callable[[], List[Citation]]) -> List[Citation]:
            result.sources_tried.append(source)
            try:
                found = lookup()
            except Exception as exc:
                result.errors.append(f"{source}: {_error_text(exc)}")
                return []
            if not isinstance(found, list):
                return []
            return [item for item in found if isinstance(item, Citation)]

        if self.library is not None:
            groups[SOURCE_LIBRARY] = attempt(
                SOURCE_LIBRARY,
                lambda: self._library_citations(query, now, result),
            )

        if self.online:
            if _is_health(text, topics):
                groups[SOURCE_PUBMED] = attempt(
                    SOURCE_PUBMED, lambda: self._pubmed(query, now)
                )
            groups[SOURCE_CROSSREF] = attempt(
                SOURCE_CROSSREF, lambda: self._crossref(query, now)
            )
            groups[SOURCE_WIKIPEDIA] = attempt(
                SOURCE_WIKIPEDIA, lambda: self._wikipedia(query, now)
            )

        citations: List[Citation] = []
        seen_ids = set()
        seen_urls = set()
        seen_titles = set()
        for source in _SOURCE_ORDER:
            for citation in groups.get(source, []):
                ident_key = citation.identifier.strip().lower()
                url_key = citation.url.strip().rstrip("/").lower()
                title_key = f"{source}:{citation.title.strip().lower()}"
                if (
                    (ident_key and ident_key in seen_ids)
                    or (url_key and url_key in seen_urls)
                    or (title_key and title_key in seen_titles)
                ):
                    continue
                if ident_key:
                    seen_ids.add(ident_key)
                if url_key:
                    seen_urls.add(url_key)
                if title_key:
                    seen_titles.add(title_key)
                citations.append(citation)
                if len(citations) >= MAX_CITATIONS:
                    break
            if len(citations) >= MAX_CITATIONS:
                break
        result.citations = citations
        return result


def research_lesson(
    text: str,
    kind: str = "",
    topics: Any = (),
    library: Any = None,
    online: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
    fetcher: Optional[Callable[[str], Any]] = None,
) -> ResearchResult:
    """Convenience wrapper around :class:`LessonResearcher`."""
    return LessonResearcher(
        library=library,
        online=online,
        timeout=timeout,
        fetcher=fetcher,
    ).research(text, kind=kind, topics=topics)
