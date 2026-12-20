"""Local "My manuals" library: import, search and cite your own documents.

Everything in this module stays on the computer.  Imported documents are
copied into a private ``manuals/`` folder inside the library root, with the
original file, extracted text, chunks, and a small JSON index.  Supported
formats are plain text, Markdown, HTML, EPUB and PDF (PDF needs the local
``pdftotext`` tool).  Nothing is downloaded and no network code is used.

Search results carry a citation: title, stored relative path, and a page,
section or line anchor plus a short snippet.  ``read_manual`` reads numbered
lines from the extracted text for a citation returned by search.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import tempfile
import textwrap
import threading
import time
import urllib.parse
import uuid
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .semantics import Lexicon, match, words as meaning_words

MANUALS_DIRNAME = "manuals"
INDEX_FILENAME = "index.json"
ORIGINALS_DIRNAME = "originals"
TEXT_DIRNAME = "text"
CHUNKS_DIRNAME = "chunks"
TMP_DIRNAME = ".tmp"
INTERNAL_DIRS = frozenset({ORIGINALS_DIRNAME, TEXT_DIRNAME, CHUNKS_DIRNAME, TMP_DIRNAME})

SUPPORTED_SUFFIXES = (
    ".txt",
    ".md",
    ".markdown",
    ".rst",
    ".html",
    ".htm",
    ".epub",
    ".pdf",
)
SOURCE_TYPES = {
    ".txt": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "rst",
    ".html": "html",
    ".htm": "html",
    ".epub": "epub",
    ".pdf": "pdf",
}

MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000
MAX_MANUALS = 500
MAX_READ_LIMIT = 2000
MAX_TITLE_CHARS = 160
MAX_SOURCE_NAME_CHARS = 200
MAX_CHUNKS_PER_DOC = 5000
MAX_CHUNKS_JSON_BYTES = 16 * 1024 * 1024
MAX_EPUB_ENTRIES = 2000
MAX_EPUB_ENTRY_BYTES = 32 * 1024 * 1024
MAX_EPUB_XML_BYTES = 4 * 1024 * 1024
MAX_EPUB_TOTAL_BYTES = 128 * 1024 * 1024
MAX_EPUB_RATIO = 200
CHUNK_CHARS = 900
WRAP_WIDTH = 110

_ID_RE = re.compile(r"^m-[0-9a-f]{8,32}$")
_MARKDOWN_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_RST_UNDERLINE = re.compile(r"^\s*([=\-~^*+#`])\1{2,}\s*$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HTML_TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")


class ManualError(ValueError):
    """A manual could not be imported, searched or read for a clear reason."""


def is_manual_storage_path(relative: str) -> bool:
    """Return True for files owned by the manuals store under ``manuals/``."""
    parts = [part for part in str(relative or "").replace("\\", "/").split("/") if part]
    if not parts or parts[0] != MANUALS_DIRNAME:
        return False
    if len(parts) == 1:
        return False
    if len(parts) == 2 and parts[1] == INDEX_FILENAME:
        return True
    return parts[1] in INTERNAL_DIRS


def pdftotext_available() -> bool:
    """Return True when the local pdftotext tool is on PATH."""
    return _find_pdftotext() is not None


def _find_pdftotext() -> Optional[str]:
    return shutil.which("pdftotext")


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _clean_title(value: Any, default: str = "") -> str:
    text = _CONTROL_RE.sub(" ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        text = re.sub(r"\s+", " ", _CONTROL_RE.sub(" ", default)).strip()
    if not text:
        raise ManualError("a manual title is required")
    if len(text) > MAX_TITLE_CHARS:
        raise ManualError(f"the title is too long (maximum {MAX_TITLE_CHARS} characters)")
    return text


def _clean_source_name(source: Path) -> str:
    name = _CONTROL_RE.sub(" ", source.name)
    name = name.strip()[:MAX_SOURCE_NAME_CHARS]
    return name or "document"


def _safe_suffix(source: Path) -> str:
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ManualError(
            "unsupported manual format "
            f"'{suffix or '(none)'}'; use " + ", ".join(SUPPORTED_SUFFIXES)
        )
    return suffix


def _clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x00", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = text.replace("\t", "    ")
    return text


def _decode_document_bytes(data: bytes, label: str = "document") -> str:
    """Decode a text document, refusing binary garbage."""
    if not data:
        raise ManualError(f"the {label} is empty")
    if b"\x00" in data:
        raise ManualError(f"the {label} looks like a binary file, not text")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise ManualError(f"the {label} is not readable text") from None
    sample = text[:20000]
    if sample:
        controls = sum(
            1 for ch in sample if ord(ch) < 32 and ch not in "\n\r\t\f"
        )
        if controls > max(4, int(len(sample) * 0.02)):
            raise ManualError(f"the {label} looks like a binary file, not text")
        if text.count("\ufffd") > max(8, len(text) // 50):
            raise ManualError(f"the {label} is not readable text")
    return text


def _normalize_lines(text: str) -> List[str]:
    """Turn extracted text into clean lines with single blank separators."""
    text = _clean_text(text)
    raw_lines = [line.rstrip() for line in text.split("\n")]
    lines: List[str] = []
    previous_blank = True
    for line in raw_lines:
        if not line.strip():
            if lines and not previous_blank:
                lines.append("")
            previous_blank = True
            continue
        lines.append(line)
        previous_blank = False
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def _collapse_spaces(text: str) -> str:
    return re.sub(r"[ \f\v]+", " ", text).strip()


def _unsafe_zip_name(name: str) -> bool:
    if not name or "\x00" in name:
        return True
    if name.startswith(("/", "\\")) or "\\" in name:
        return True
    if re.match(r"^[A-Za-z]:", name):
        return True
    parts = [part for part in name.split("/") if part not in ("", ".")]
    return any(part == ".." for part in parts)


def _zip_relative_path(base_dir: str, href: str) -> Optional[str]:
    """Resolve an EPUB href inside the archive, refusing escapes."""
    if not isinstance(href, str) or not href:
        return None
    href = urllib.parse.unquote(href.split("#", 1)[0])
    if not href or _unsafe_zip_name(href):
        return None
    if href.startswith("/"):
        return None
    joined = posixpath.normpath(posixpath.join(base_dir, href)) if base_dir else posixpath.normpath(href)
    if joined in ("", ".", "..") or joined.startswith("../") or joined.startswith("/"):
        return None
    if _unsafe_zip_name(joined):
        return None
    return joined


def _xml_root(data: bytes, label: str) -> ElementTree.Element:
    if b"<!ENTITY" in data.upper():
        raise ManualError(f"the EPUB {label} contains an unsafe entity declaration")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ManualError(f"the EPUB {label} is not valid XML: {exc}") from None


def _local_name(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _html_title(text: str) -> str:
    found = _HTML_TITLE_RE.search(text or "")
    if not found:
        return ""
    raw = re.sub(r"(?is)<[^>]+>", " ", found.group(1))
    return _collapse_spaces(html.unescape(raw))[:MAX_TITLE_CHARS]


class _HTMLBlockParser(HTMLParser):
    """Collect readable paragraphs and headings from HTML, dropping scripts."""

    SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "head", "svg"})
    BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "section",
            "article",
            "main",
            "header",
            "footer",
            "aside",
            "blockquote",
            "pre",
            "li",
            "ul",
            "ol",
            "tr",
            "table",
            "dt",
            "dd",
            "figure",
            "figcaption",
            "hr",
        }
    )

    def __init__(self, default_section: str = "", max_chars: int = MAX_TEXT_CHARS) -> None:
        super().__init__(convert_charrefs=True)
        self.section = default_section or ""
        self.max_chars = max(1, int(max_chars))
        self.total_chars = 0
        self.blocks: List[Tuple[str, str]] = []
        self._buffer: List[str] = []
        self._skip_depth = 0
        self._heading_tag = ""
        self._heading_buffer: List[str] = []

    def _count(self, text: str) -> None:
        self.total_chars += len(text)
        if self.total_chars > self.max_chars:
            raise ManualError(
                f"the document text is too long (maximum {self.max_chars} characters)"
            )

    def _flush(self) -> None:
        text = "".join(self._buffer)
        self._buffer = []
        if not text.strip():
            return
        for raw_line in text.split("\n"):
            line = _collapse_spaces(raw_line)
            if not line:
                continue
            self._count(line)
            self.blocks.append((self.section, line))

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = str(tag or "").lower()
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._flush()
            if self._heading_tag:
                self.handle_endtag(self._heading_tag)
            self._heading_tag = tag
            self._heading_buffer = []
            return
        if tag == "br":
            self._buffer.append("\n")
            return
        if tag in ("td", "th"):
            self._buffer.append(" ")
            return
        if tag in self.BLOCK_TAGS:
            self._flush()

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = str(tag or "").lower()
        if tag in self.SKIP_TAGS:
            return
        if self._skip_depth:
            return
        if tag == "br":
            self._buffer.append("\n")
        elif tag in self.BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        tag = str(tag or "").lower()
        if tag in self.SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == self._heading_tag:
            heading = _collapse_spaces("".join(self._heading_buffer))
            self._heading_buffer = []
            self._heading_tag = ""
            if heading:
                self._count(heading)
                self.section = heading
                self.blocks.append((heading, heading))
            return
        if tag in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._heading_tag:
            self._heading_buffer.append(data)
        else:
            self._buffer.append(data)

    def close(self) -> None:
        super().close()
        if self._heading_tag:
            heading = _collapse_spaces("".join(self._heading_buffer))
            self._heading_buffer = []
            self._heading_tag = ""
            if heading:
                self._count(heading)
                self.section = heading
                self.blocks.append((heading, heading))
        self._flush()


def _blocks_to_records(blocks: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    """Turn paragraph blocks into wrapped, section-tagged text lines."""
    records: List[Dict[str, Any]] = []
    for section, text in blocks:
        lines: List[str] = []
        for raw in text.split("\n"):
            collapsed = _collapse_spaces(raw)
            if not collapsed:
                continue
            wrapped = textwrap.wrap(
                collapsed,
                width=WRAP_WIDTH,
                break_long_words=False,
                break_on_hyphens=False,
            ) or [collapsed]
            lines.extend(wrapped)
        if not lines:
            continue
        if records and records[-1]["text"] != "":
            records.append({"text": "", "page": None, "section": section})
        for line in lines:
            records.append({"text": line, "page": None, "section": section})
    while records and not records[-1]["text"].strip():
        records.pop()
    return records


class Manuals:
    """Private local store for a user's own manuals."""

    def __init__(
        self,
        root: Path,
        lexicon: Optional[Lexicon] = None,
        *,
        max_source_bytes: int = MAX_SOURCE_BYTES,
        max_text_chars: int = MAX_TEXT_CHARS,
        max_manuals: int = MAX_MANUALS,
    ) -> None:
        self.root = Path(root)
        self.lexicon = lexicon
        self.max_source_bytes = int(max_source_bytes)
        self.max_text_chars = int(max_text_chars)
        self.max_manuals = int(max_manuals)
        self.store_dir = self.root / MANUALS_DIRNAME
        self.index_path = self.store_dir / INDEX_FILENAME
        self.originals_dir = self.store_dir / ORIGINALS_DIRNAME
        self.text_dir = self.store_dir / TEXT_DIRNAME
        self.chunks_dir = self.store_dir / CHUNKS_DIRNAME
        self.tmp_dir = self.store_dir / TMP_DIRNAME
        self._lock = threading.RLock()

    # -- path safety -----------------------------------------------------
    def _check_store(self) -> None:
        targets = (
            self.store_dir,
            self.originals_dir,
            self.text_dir,
            self.chunks_dir,
            self.tmp_dir,
        )
        if is_link_like(self.store_dir):
            raise ManualError("the manuals folder must not be a symbolic link")
        if self.store_dir.exists() and not self.store_dir.is_dir():
            raise ManualError("the manuals folder is not a directory")
        if is_link_like(self.index_path):
            raise ManualError("the manuals index must not be a symbolic link")
        for path in targets[1:]:
            if is_link_like(path):
                raise ManualError(f"the manuals folder {path.name} must not be a symbolic link")
            if path.exists() and not path.is_dir():
                raise ManualError(f"the manuals path {path.name} is not a directory")

    def _ensure_dirs(self) -> None:
        self._check_store()
        for path in (self.store_dir, self.originals_dir, self.text_dir, self.chunks_dir, self.tmp_dir):
            if is_link_like(path):
                raise ManualError("manual storage must not use symbolic links")
            try:
                ensure_private_dir(path)
            except OSError as exc:
                raise ManualError(f"the manuals folder could not be created: {exc}") from None

    def _safe_doc_id(self, value: Any) -> str:
        ident = str(value or "").strip()
        if not _ID_RE.match(ident):
            raise ManualError("choose a manual by its id from the list or a search result")
        return ident

    def _original_path(self, doc: Dict[str, Any]) -> Path:
        suffix = str(doc.get("suffix") or "")
        if suffix not in SOURCE_TYPES:
            raise ManualError("the manual record has an unsupported file type")
        return self.originals_dir / f"{self._safe_doc_id(doc.get('id'))}{suffix}"

    def _text_path(self, doc: Dict[str, Any]) -> Path:
        return self.text_dir / f"{self._safe_doc_id(doc.get('id'))}.txt"

    def _chunks_path(self, doc: Dict[str, Any]) -> Path:
        return self.chunks_dir / f"{self._safe_doc_id(doc.get('id'))}.json"

    # -- index -----------------------------------------------------------
    def _empty_index(self) -> Dict[str, Any]:
        return {"version": 1, "updated": time.time(), "documents": []}

    def _load_index(self) -> Dict[str, Any]:
        self._check_store()
        if not self.index_path.is_file():
            return self._empty_index()
        if is_link_like(self.index_path):
            raise ManualError("the manuals index must not be a symbolic link")
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise ManualError(f"the manuals index could not be read: {exc}") from None
        if not isinstance(raw, dict):
            raise ManualError("the manuals index has an unexpected format")
        documents = raw.get("documents")
        if not isinstance(documents, list):
            raise ManualError("the manuals index has no document list")
        clean: List[Dict[str, Any]] = []
        for item in documents:
            if not isinstance(item, dict):
                continue
            try:
                ident = self._safe_doc_id(item.get("id"))
            except ManualError:
                continue
            try:
                title = _clean_title(item.get("title"), default="Untitled manual")
            except ManualError:
                title = "Untitled manual"
            suffix = str(item.get("suffix") or "").lower()
            if suffix not in SOURCE_TYPES:
                continue
            try:
                byte_count = max(0, int(item.get("bytes") or 0))
                char_count = max(0, int(item.get("chars") or 0))
                line_count = max(0, int(item.get("lines") or 0))
                chunk_count = max(0, int(item.get("chunks") or 0))
            except (TypeError, ValueError):
                continue
            clean.append(
                {
                    "id": ident,
                    "title": title,
                    "source": str(item.get("source") or "")[:MAX_SOURCE_NAME_CHARS],
                    "source_name": str(item.get("source_name") or item.get("source") or "")[
                        :MAX_SOURCE_NAME_CHARS
                    ],
                    "source_type": SOURCE_TYPES[suffix],
                    "suffix": suffix,
                    "sha256": str(item.get("sha256") or ""),
                    "bytes": byte_count,
                    "chars": char_count,
                    "lines": line_count,
                    "chunks": chunk_count,
                    "imported_at": str(item.get("imported_at") or ""),
                    "original_path": f"{MANUALS_DIRNAME}/{ORIGINALS_DIRNAME}/{ident}{suffix}",
                    "text_path": f"{MANUALS_DIRNAME}/{TEXT_DIRNAME}/{ident}.txt",
                }
            )
        return {"version": 1, "updated": float(raw.get("updated") or 0.0), "documents": clean}

    def _save_index(self, documents: List[Dict[str, Any]]) -> None:
        self._ensure_dirs()
        if is_link_like(self.index_path):
            raise ManualError("the manuals index must not be a symbolic link")
        payload = {
            "version": 1,
            "updated": time.time(),
            "documents": list(documents),
        }
        write_private_text(
            self.index_path,
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
        harden_file(self.index_path)

    def _public_doc(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        keys = (
            "id",
            "title",
            "source",
            "source_name",
            "source_type",
            "suffix",
            "sha256",
            "bytes",
            "chars",
            "lines",
            "chunks",
            "imported_at",
            "original_path",
            "text_path",
        )
        out = {key: doc.get(key) for key in keys}
        out["path"] = doc.get("original_path")
        return out

    def list_manuals(self) -> List[Dict[str, Any]]:
        """Return metadata for imported manuals, newest first."""
        documents = self._load_index()["documents"]
        items = [self._public_doc(doc) for doc in documents]
        items.sort(key=lambda item: (item.get("imported_at") or "", item.get("title") or ""), reverse=True)
        return items

    # -- source reading --------------------------------------------------
    def _read_source(self, source: Path) -> bytes:
        if str(source) == "":
            raise ManualError("a manual file path is required")
        if is_link_like(source) or os.path.islink(source):
            raise ManualError("symbolic links are not accepted as manual sources")
        try:
            info = os.stat(source, follow_symlinks=False)
        except OSError as exc:
            raise ManualError(f"the manual file could not be opened: {exc}") from None
        if stat.S_ISLNK(info.st_mode):
            raise ManualError("symbolic links are not accepted as manual sources")
        if not stat.S_ISREG(info.st_mode):
            raise ManualError("the manual source must be a regular file")
        if info.st_size <= 0:
            raise ManualError("the manual file is empty")
        if info.st_size > self.max_source_bytes:
            raise ManualError(
                f"the manual file is too large ({info.st_size} bytes; "
                f"maximum {self.max_source_bytes} bytes)"
            )
        flags = os.O_RDONLY
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(str(source), flags)
        except OSError as exc:
            raise ManualError(f"the manual file could not be opened: {exc}") from None
        try:
            with os.fdopen(descriptor, "rb") as handle:
                data = handle.read(self.max_source_bytes + 1)
        except OSError as exc:
            raise ManualError(f"the manual file could not be read: {exc}") from None
        if len(data) > self.max_source_bytes:
            raise ManualError(
                f"the manual file is too large; maximum {self.max_source_bytes} bytes"
            )
        if not data:
            raise ManualError("the manual file is empty")
        return data

    # -- extraction ------------------------------------------------------
    def _text_extract(self, data: bytes, suffix: str) -> List[Dict[str, Any]]:
        text = _decode_document_bytes(data)
        if len(text) > self.max_text_chars:
            raise ManualError(
                f"the document text is too long (maximum {self.max_text_chars} characters)"
            )
        lines = _normalize_lines(text)
        if not lines:
            raise ManualError("the document has no readable text")
        records: List[Dict[str, Any]] = []
        section = ""
        if suffix in (".md", ".markdown"):
            for line in lines:
                heading = _MARKDOWN_HEADING.match(line)
                if heading:
                    section = _collapse_spaces(heading.group(2))[:MAX_TITLE_CHARS]
                    records.append({"text": line.strip(), "page": None, "section": section})
                else:
                    records.append({"text": line, "page": None, "section": section})
        elif suffix == ".rst":
            index = 0
            while index < len(lines):
                line = lines[index]
                if (
                    index + 1 < len(lines)
                    and line.strip()
                    and _RST_UNDERLINE.match(lines[index + 1])
                    and len(lines[index + 1].strip()) >= len(line.strip())
                ):
                    section = _collapse_spaces(line)[:MAX_TITLE_CHARS]
                    records.append({"text": line.strip(), "page": None, "section": section})
                    index += 2
                    continue
                records.append({"text": line, "page": None, "section": section})
                index += 1
        else:
            records = [{"text": line, "page": None, "section": ""} for line in lines]
        if sum(len(item["text"]) for item in records) > self.max_text_chars:
            raise ManualError(
                f"the document text is too long (maximum {self.max_text_chars} characters)"
            )
        return records

    def _html_extract(self, text: str, default_section: str = "") -> List[Dict[str, Any]]:
        if len(text) > self.max_text_chars * 4:
            raise ManualError(
                "the HTML document is too large to read safely "
                f"(maximum {self.max_text_chars * 4} characters)"
            )
        title = _html_title(text) or default_section
        parser = _HTMLBlockParser(default_section=title, max_chars=self.max_text_chars)
        try:
            parser.feed(text)
            parser.close()
        except ManualError:
            raise
        except Exception as exc:
            raise ManualError(f"the HTML document could not be read: {exc}") from None
        records = _blocks_to_records(parser.blocks)
        if not records:
            raise ManualError("the document has no readable text")
        return records

    def _extract_html(self, data: bytes) -> List[Dict[str, Any]]:
        text = _decode_document_bytes(data, "HTML file")
        if not text.strip():
            raise ManualError("the document has no readable text")
        return self._html_extract(text)

    def _zip_member_bytes(
        self, archive: zipfile.ZipFile, name: str, max_bytes: int, label: str
    ) -> bytes:
        try:
            info = archive.getinfo(name)
        except KeyError:
            raise ManualError(f"the EPUB is missing {label}") from None
        if info.flag_bits & 0x1:
            raise ManualError("encrypted EPUB files are not supported")
        if info.file_size > max_bytes:
            raise ManualError(f"the EPUB {label} is too large to read safely")
        try:
            with archive.open(info) as handle:
                data = handle.read(max_bytes + 1)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            raise ManualError(f"the EPUB {label} could not be read: {exc}") from None
        if len(data) > max_bytes:
            raise ManualError(f"the EPUB {label} is too large to read safely")
        return data

    def _validate_epub_archive(self, archive: zipfile.ZipFile) -> None:
        infos = archive.infolist()
        if not infos:
            raise ManualError("the EPUB archive is empty")
        if len(infos) > MAX_EPUB_ENTRIES:
            raise ManualError("the EPUB archive has too many entries")
        total = 0
        for info in infos:
            if _unsafe_zip_name(info.filename):
                raise ManualError("the EPUB archive contains an unsafe path")
            if info.flag_bits & 0x1:
                raise ManualError("encrypted EPUB files are not supported")
            if info.file_size < 0 or info.compress_size < 0:
                raise ManualError("the EPUB archive has invalid entry sizes")
            total += info.file_size
            if total > MAX_EPUB_TOTAL_BYTES:
                raise ManualError("the EPUB archive is too large when unpacked")
            if info.file_size > MAX_EPUB_ENTRY_BYTES:
                raise ManualError("the EPUB archive contains an oversized entry")
            if info.file_size > 0:
                if info.compress_size == 0:
                    raise ManualError("the EPUB archive contains an unsafe compressed entry")
                if info.file_size > 256 * 1024:
                    ratio = info.file_size / max(1, info.compress_size)
                    if ratio > MAX_EPUB_RATIO:
                        raise ManualError(
                            "the EPUB archive looks like a zip bomb (compression ratio is too high)"
                        )

    def _epub_extract(self, data: bytes) -> List[Dict[str, Any]]:
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, OSError):
            raise ManualError("the EPUB file is not a valid zip archive") from None
        with archive:
            self._validate_epub_archive(archive)
            if "mimetype" in archive.namelist():
                try:
                    mimetype = self._zip_member_bytes(archive, "mimetype", 200, "mimetype")
                except ManualError:
                    mimetype = b""
                if mimetype and mimetype.strip() not in (b"application/epub+zip",):
                    raise ManualError("the file does not have an EPUB mimetype")
            container_bytes = self._zip_member_bytes(
                archive, "META-INF/container.xml", MAX_EPUB_XML_BYTES, "container.xml"
            )
            container = _xml_root(container_bytes, "container.xml")
            opf_path = ""
            for element in container.iter():
                if _local_name(element.tag) != "rootfile":
                    continue
                candidate = element.attrib.get("full-path") or ""
                if candidate and not _unsafe_zip_name(candidate):
                    opf_path = posixpath.normpath(candidate)
                    break
            if not opf_path:
                raise ManualError("the EPUB container does not name a package file")
            opf_bytes = self._zip_member_bytes(
                archive, opf_path, MAX_EPUB_XML_BYTES, "package file"
            )
            opf = _xml_root(opf_bytes, "package file")
            base_dir = posixpath.dirname(opf_path)
            manifest: Dict[str, Dict[str, str]] = {}
            for element in opf.iter():
                if _local_name(element.tag) != "item":
                    continue
                ident = (element.attrib.get("id") or "").strip()
                href = (element.attrib.get("href") or "").strip()
                if not ident or not href:
                    continue
                media_type = (element.attrib.get("media-type") or "").strip().lower()
                properties = (element.attrib.get("properties") or "").strip().lower()
                manifest[ident] = {
                    "href": href,
                    "media_type": media_type,
                    "properties": properties,
                }
            spine_ids: List[str] = []
            for element in opf.iter():
                if _local_name(element.tag) != "itemref":
                    continue
                if (element.attrib.get("linear") or "").strip().lower() == "no":
                    continue
                idref = (element.attrib.get("idref") or "").strip()
                if idref in manifest:
                    spine_ids.append(idref)
            if not spine_ids:
                for ident, item in manifest.items():
                    href = item.get("href", "")
                    media = item.get("media_type", "")
                    if media in ("application/xhtml+xml", "text/html") or href.lower().endswith(
                        (".xhtml", ".html", ".htm")
                    ):
                        spine_ids.append(ident)
            if not spine_ids:
                raise ManualError("the EPUB has no readable chapters in its spine")
            all_records: List[Dict[str, Any]] = []
            for order, ident in enumerate(spine_ids, 1):
                item = manifest.get(ident)
                if not item:
                    continue
                href = item.get("href", "")
                media = item.get("media_type", "")
                if media and media not in (
                    "application/xhtml+xml",
                    "text/html",
                    "application/xml",
                    "text/xml",
                ):
                    continue
                if not media and not href.lower().endswith((".xhtml", ".html", ".htm", ".xml")):
                    continue
                chapter_path = _zip_relative_path(base_dir, href)
                if not chapter_path or chapter_path not in archive.namelist():
                    continue
                raw = self._zip_member_bytes(
                    archive, chapter_path, MAX_EPUB_XML_BYTES, f"chapter {order}"
                )
                chapter_text = _decode_document_bytes(raw, f"EPUB chapter {order}")
                chapter_title = _html_title(chapter_text)
                if not chapter_title:
                    chapter_title = Path(chapter_path).stem.replace("_", " ") or f"Chapter {order}"
                blocks = self._html_extract(chapter_text, default_section=chapter_title)
                if blocks:
                    if all_records and all_records[-1]["text"].strip():
                        all_records.append({"text": "", "page": None, "section": chapter_title})
                    all_records.extend(blocks)
            while all_records and not all_records[-1]["text"].strip():
                all_records.pop()
            if not all_records:
                raise ManualError("the EPUB has no readable text")
            if sum(len(item["text"]) for item in all_records) > self.max_text_chars:
                raise ManualError(
                    f"the document text is too long (maximum {self.max_text_chars} characters)"
                )
            return all_records

    def _pdf_extract(self, data: bytes) -> List[Dict[str, Any]]:
        binary = _find_pdftotext()
        if not binary:
            raise ManualError(
                "PDF import needs the local pdftotext tool. Install it or convert "
                "the PDF to text first; no file was imported."
            )
        if b"%PDF-" not in data[:2048]:
            raise ManualError("the file does not look like a PDF document")
        self._ensure_dirs()
        work_dir = ""
        try:
            work_dir = tempfile.mkdtemp(prefix="pdf-", dir=str(self.tmp_dir))
            ensure_private_dir(Path(work_dir))
            input_path = Path(work_dir) / "input.pdf"
            output_path = Path(work_dir) / "output.txt"
            input_path.write_bytes(data)
            harden_file(input_path)
            try:
                completed = subprocess.run(
                    [binary, "-enc", "UTF-8", str(input_path), str(output_path)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=90,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise ManualError(f"the PDF text extraction tool failed: {exc}") from None
            if completed.returncode != 0:
                message = completed.stderr.decode("utf-8", errors="replace").strip()
                message = message.splitlines()[0][:200] if message else ""
                raise ManualError(
                    "the PDF text extraction tool failed"
                    + (f": {message}" if message else "")
                )
            if not output_path.is_file():
                raise ManualError("the PDF text extraction tool made no text output")
            size = output_path.stat().st_size
            limit_bytes = self.max_text_chars * 4 + 65536
            if size > limit_bytes:
                raise ManualError(
                    f"the document text is too long (maximum {self.max_text_chars} characters)"
                )
            raw_text = output_path.read_text(encoding="utf-8", errors="replace")
        finally:
            if work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)
        if len(raw_text) > self.max_text_chars:
            raise ManualError(
                f"the document text is too long (maximum {self.max_text_chars} characters)"
            )
        pages = raw_text.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        records: List[Dict[str, Any]] = []
        for page_number, page_text in enumerate(pages, 1):
            page_lines = _normalize_lines(page_text)
            if not page_lines:
                continue
            if records and records[-1]["text"].strip():
                records.append({"text": "", "page": None, "section": ""})
            for line in page_lines:
                records.append({"text": line, "page": page_number, "section": ""})
        while records and not records[-1]["text"].strip():
            records.pop()
        if not records:
            raise ManualError(
                "the PDF has no readable text; it may be scanned images and need OCR"
            )
        return records

    def _extract(self, data: bytes, suffix: str) -> List[Dict[str, Any]]:
        if suffix == ".pdf":
            return self._pdf_extract(data)
        if suffix == ".epub":
            return self._epub_extract(data)
        if suffix in (".html", ".htm"):
            return self._extract_html(data)
        return self._text_extract(data, suffix)

    # -- chunking --------------------------------------------------------
    @staticmethod
    def _build_chunks(records: List[Dict[str, Any]], chunk_chars: int = CHUNK_CHARS) -> List[Dict[str, Any]]:
        chunks: List[Dict[str, Any]] = []
        current: Optional[Dict[str, Any]] = None

        def flush() -> None:
            nonlocal current
            if current is not None:
                text = current.get("text", "").strip()
                if text:
                    current["text"] = text
                    current["chars"] = len(text)
                    current["order"] = len(chunks) + 1
                    chunks.append(current)
            current = None

        for line_number, record in enumerate(records, 1):
            text = str(record.get("text") or "").strip()
            if not text:
                continue
            page = record.get("page")
            section = str(record.get("section") or "")
            if current is not None and (
                current.get("page") != page or current.get("section", "") != section
            ):
                flush()
            if (
                current is not None
                and len(current.get("text", "")) + 1 + len(text) > chunk_chars
            ):
                flush()
            if len(text) > chunk_chars:
                flush()
                for start in range(0, len(text), chunk_chars):
                    part = text[start : start + chunk_chars].strip()
                    if not part:
                        continue
                    chunks.append(
                        {
                            "text": part,
                            "line": line_number,
                            "line_end": line_number,
                            "line_numbers": [line_number],
                            "page": page,
                            "section": section,
                            "chars": len(part),
                            "order": len(chunks) + 1,
                        }
                    )
                continue
            if current is None:
                current = {
                    "text": text,
                    "line": line_number,
                    "line_end": line_number,
                    "line_numbers": [line_number],
                    "page": page,
                    "section": section,
                    "chars": len(text),
                }
            else:
                current["text"] = current.get("text", "") + "\n" + text
                current["line_end"] = line_number
                current.setdefault("line_numbers", [current.get("line", line_number)]).append(
                    line_number
                )
        flush()
        if len(chunks) > MAX_CHUNKS_PER_DOC:
            raise ManualError(
                f"the document is too long to index (maximum {MAX_CHUNKS_PER_DOC} chunks)"
            )
        return chunks

    # -- writing ---------------------------------------------------------
    def _write_bytes_private(self, path: Path, data: bytes) -> None:
        if is_link_like(path):
            raise ManualError("manual storage must not use symbolic links")
        path.parent.mkdir(parents=True, exist_ok=True)
        if is_link_like(path.parent):
            raise ManualError("manual storage must not use symbolic links")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            harden_file(temporary)
            os.replace(temporary, path)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise
        harden_file(path)

    def _cleanup_files(self, doc_id: str, suffix: str) -> None:
        for path in (
            self.originals_dir / f"{doc_id}{suffix}",
            self.text_dir / f"{doc_id}.txt",
            self.chunks_dir / f"{doc_id}.json",
        ):
            try:
                if path.is_file() or is_link_like(path):
                    path.unlink()
            except OSError:
                pass

    # -- public API ------------------------------------------------------
    def import_manual(self, source_path: str | Path, title: Optional[str] = None) -> Dict[str, Any]:
        """Import one local document and return its metadata.

        The source file is copied into the private manuals folder.  No network
        request is made.  Symlinks, unsupported types, binary junk, oversized
        files and unsafe archives are refused with :class:`ManualError`.
        """
        if source_path is None or str(source_path).strip() == "":
            raise ManualError("a manual file path is required")
        source = Path(str(source_path)).expanduser()
        suffix = _safe_suffix(source)
        clean_title = _clean_title(title, default=source.stem.replace("_", " ") or source.name)
        source_name = _clean_source_name(source)
        data = self._read_source(source)
        records = self._extract(data, suffix)
        lines = [str(item.get("text") or "") for item in records]
        text = "\n".join(lines) + ("\n" if lines else "")
        chunks = self._build_chunks(records)

        with self._lock:
            self._ensure_dirs()
            index = self._load_index()
            documents = list(index["documents"])
            if len(documents) >= self.max_manuals:
                raise ManualError(
                    f"the manuals library is full (maximum {self.max_manuals} manuals); "
                    "remove one before adding more"
                )
            existing_ids = {doc["id"] for doc in documents}
            doc_id = ""
            for _ in range(20):
                candidate = "m-" + uuid.uuid4().hex[:12]
                if candidate not in existing_ids:
                    doc_id = candidate
                    break
            if not doc_id:
                raise ManualError("could not create a unique manual id; try again")
            original_path = self.originals_dir / f"{doc_id}{suffix}"
            text_path = self.text_dir / f"{doc_id}.txt"
            chunks_path = self.chunks_dir / f"{doc_id}.json"
            try:
                self._write_bytes_private(original_path, data)
                write_private_text(text_path, text)
                harden_file(text_path)
                write_private_text(
                    chunks_path,
                    json.dumps({"version": 1, "id": doc_id, "chunks": chunks}, ensure_ascii=False)
                    + "\n",
                )
                harden_file(chunks_path)
                stamp = _now_iso()
                doc = {
                    "id": doc_id,
                    "title": clean_title,
                    "source": source_name,
                    "source_name": source_name,
                    "source_type": SOURCE_TYPES[suffix],
                    "suffix": suffix,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "bytes": len(data),
                    "chars": len(text),
                    "lines": len(lines),
                    "chunks": len(chunks),
                    "imported_at": stamp,
                    "original_path": f"{MANUALS_DIRNAME}/{ORIGINALS_DIRNAME}/{doc_id}{suffix}",
                    "text_path": f"{MANUALS_DIRNAME}/{TEXT_DIRNAME}/{doc_id}.txt",
                }
                documents.append(doc)
                self._save_index(documents)
            except ManualError:
                self._cleanup_files(doc_id, suffix)
                raise
            except OSError as exc:
                self._cleanup_files(doc_id, suffix)
                raise ManualError(f"the manual could not be saved: {exc}") from None
            out = self._public_doc(doc)
            out["ok"] = True
            return out

    def search_manuals(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Search imported manuals and return cited chunk matches."""
        text = str(query or "").strip()
        if not text:
            return []
        try:
            count = int(limit)
        except (TypeError, ValueError):
            count = 8
        count = max(1, min(50, count))
        with self._lock:
            index = self._load_index()
            documents = list(index["documents"])
        results: List[Tuple[float, Dict[str, Any]]] = []
        query_lower = text.casefold()
        query_terms = [term for term in re.findall(r"[A-Za-z0-9_]{2,}", text.casefold())]
        for doc in documents:
            doc_id = doc["id"]
            chunk_path = self.chunks_dir / f"{doc_id}.json"
            if is_link_like(chunk_path) or not chunk_path.is_file():
                continue
            try:
                if chunk_path.stat().st_size > MAX_CHUNKS_JSON_BYTES:
                    continue
                raw = json.loads(chunk_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError):
                continue
            chunks = raw.get("chunks") if isinstance(raw, dict) else None
            if not isinstance(chunks, list):
                continue
            for chunk in chunks[:MAX_CHUNKS_PER_DOC]:
                if not isinstance(chunk, dict):
                    continue
                chunk_text = str(chunk.get("text") or "").strip()
                if not chunk_text:
                    continue
                body = f"{doc['title']}\n{chunk_text}"
                found = match(text, body, lexicon=self.lexicon)
                if not found.useful:
                    continue
                chunk_lower = chunk_text.casefold()
                score = float(found.score)
                if query_lower and query_lower in chunk_lower:
                    score += 0.35
                elif query_terms:
                    hits = sum(1 for term in set(query_terms) if term in chunk_lower)
                    if hits:
                        score += min(0.3, 0.12 * hits)
                if query_lower and query_lower in str(doc["title"]).casefold():
                    score += 0.15
                line = int(chunk.get("line") or 1)
                line_end = int(chunk.get("line_end") or line)
                chunk_lines = chunk_text.split("\n")
                line_map = chunk.get("line_numbers")
                if not isinstance(line_map, list) or len(line_map) != len(chunk_lines):
                    line_map = [line] * len(chunk_lines)
                best_index = 0
                best_line_score = -1.0
                for index, candidate in enumerate(chunk_lines):
                    lowered = candidate.casefold()
                    score = 0.0
                    if query_lower and query_lower in lowered:
                        score += 2.0
                    if query_terms:
                        score += sum(1 for term in set(query_terms) if term in lowered)
                    if score > best_line_score:
                        best_line_score = score
                        best_index = index
                try:
                    chosen_line = int(line_map[best_index])
                except (TypeError, ValueError):
                    chosen_line = line
                if not (line <= chosen_line <= line_end):
                    chosen_line = line
                line = chosen_line
                page = chunk.get("page")
                section = str(chunk.get("section") or "").strip()
                snippet = self._snippet(chunk_text, query_terms, query_lower)
                if page is not None:
                    citation = f"{doc['title']} — page {page}"
                elif section:
                    citation = f"{doc['title']} — section: {section}"
                else:
                    citation = f"{doc['title']} — line {line}"
                item: Dict[str, Any] = {
                    "id": doc_id,
                    "title": doc["title"],
                    "path": doc["original_path"],
                    "source_type": doc["source_type"],
                    "source_name": doc["source_name"],
                    "snippet": snippet,
                    "line": line,
                    "line_end": line_end,
                    "page": page,
                    "section": section or None,
                    "citation": citation,
                    "score": round(score, 4),
                    "reason": found.reason(),
                }
                results.append((score, item))
        results.sort(
            key=lambda pair: (
                -pair[0],
                pair[1]["title"].casefold(),
                pair[1]["line"],
            )
        )
        out: List[Dict[str, Any]] = []
        seen = set()
        for _score, item in results:
            key = (item["id"], item["line"], item["snippet"])
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= count:
                break
        return out

    @staticmethod
    def _snippet(text: str, terms: List[str], phrase: str) -> str:
        collapsed = re.sub(r"\s+", " ", text).strip()
        lowered = collapsed.casefold()
        position = -1
        if phrase:
            position = lowered.find(phrase)
        if position < 0:
            for term in terms:
                position = lowered.find(term)
                if position >= 0:
                    break
        if position < 0:
            position = 0
        start = max(0, position - 60)
        end = min(len(collapsed), start + 240)
        snippet = collapsed[start:end].strip()
        if start > 0:
            snippet = "…" + snippet
        if end < len(collapsed):
            snippet = snippet + "…"
        return snippet

    def _find_document(self, documents: List[Dict[str, Any]], manual_id: str) -> Dict[str, Any]:
        for doc in documents:
            if doc.get("id") == manual_id:
                return doc
        raise ManualError(f"no manual found with id {manual_id!r}")

    def read_manual(
        self, citation: Any, offset: int = 1, limit: int = 200
    ) -> Dict[str, Any]:
        """Read numbered lines for one manual citation result or manual id."""
        if isinstance(citation, dict):
            ident = self._safe_doc_id(citation.get("id"))
        else:
            ident = self._safe_doc_id(citation)
        if isinstance(offset, bool) or isinstance(limit, bool):
            raise ManualError("offset and limit must be whole numbers")
        try:
            start_line = int(offset)
            count = int(limit)
        except (TypeError, ValueError):
            raise ManualError("offset and limit must be whole numbers") from None
        start_line = max(1, start_line)
        count = max(1, min(MAX_READ_LIMIT, count))
        with self._lock:
            index = self._load_index()
            doc = self._find_document(index["documents"], ident)
            text_path = self._text_path(doc)
            if is_link_like(text_path) or not text_path.is_file():
                raise ManualError("the manual text file is missing or unsafe")
            if text_path.stat().st_size > self.max_text_chars * 4 + 65536:
                raise ManualError("the manual text file is too large to read safely")
            try:
                raw = text_path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise ManualError(f"the manual text could not be read: {exc}") from None
            anchors: Dict[int, Dict[str, Any]] = {}
            chunk_path = self._chunks_path(doc)
            if not is_link_like(chunk_path) and chunk_path.is_file():
                try:
                    data = json.loads(chunk_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and isinstance(data.get("chunks"), list):
                        for chunk in data["chunks"]:
                            if not isinstance(chunk, dict):
                                continue
                            try:
                                first = int(chunk.get("line") or 0)
                                last = int(chunk.get("line_end") or first)
                            except (TypeError, ValueError):
                                continue
                            if first <= 0:
                                continue
                            for number in range(first, min(last, first + 5000) + 1):
                                anchors.setdefault(
                                    number,
                                    {
                                        "page": chunk.get("page"),
                                        "section": str(chunk.get("section") or "") or None,
                                    },
                                )
                except (OSError, ValueError, UnicodeError):
                    anchors = {}
        lines = raw.splitlines()
        total = len(lines)
        start_index = min(start_line - 1, total)
        end_index = min(start_index + count, total)
        numbered: List[Dict[str, Any]] = []
        for zero_index in range(start_index, end_index):
            number = zero_index + 1
            anchor = anchors.get(number, {})
            numbered.append(
                {
                    "line": number,
                    "text": lines[zero_index],
                    "page": anchor.get("page"),
                    "section": anchor.get("section"),
                }
            )
        formatted = "\n".join(f"{item['line']}| {item['text']}" for item in numbered)
        return {
            "ok": True,
            "id": ident,
            "title": doc["title"],
            "path": doc["original_path"],
            "text_path": doc["text_path"],
            "source_type": doc["source_type"],
            "offset": start_line,
            "limit": count,
            "total_lines": total,
            "lines": numbered,
            "text": formatted,
        }

    def remove_manual(self, manual_id: str) -> Dict[str, Any]:
        """Remove one imported manual and its stored files."""
        ident = self._safe_doc_id(manual_id)
        with self._lock:
            self._ensure_dirs()
            index = self._load_index()
            documents = list(index["documents"])
            doc = self._find_document(documents, ident)
            remaining = [item for item in documents if item.get("id") != ident]
            self._save_index(remaining)
            self._cleanup_files(ident, str(doc.get("suffix") or ""))
            return {"ok": True, "id": ident, "title": doc["title"]}
