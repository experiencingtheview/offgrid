"""Local "My manuals" import, citations, search, reading and safety checks."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from offgrid.library import Library
from offgrid.manuals import ManualError, Manuals, pdftotext_available


def _make_epub(path: Path, chapters: list[tuple[str, str]], title: str = "Field Guide") -> None:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""
    manifest = []
    spine = []
    for index, (name, _body) in enumerate(chapters, 1):
        manifest.append(
            f'<item id="c{index}" href="text/{name}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="c{index}"/>')
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title>
  </metadata>
  <manifest>{''.join(manifest)}</manifest>
  <spine>{''.join(spine)}</spine>
</package>
"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        for name, body in chapters:
            archive.writestr(f"OEBPS/text/{name}", body)
    return container, opf, chapters


def _make_pdf(path: Path, text: str) -> None:
    """Write a tiny valid one-page PDF with one line of text."""

    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = f"BT /F1 12 Tf 20 100 Td ({esc(text)}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_at = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode(
            "ascii"
        )
    )
    path.write_bytes(bytes(out))


class ManualsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "library"
        self.root.mkdir()
        self.sources = Path(self.tmp.name) / "sources"
        self.sources.mkdir()
        self.manuals = Manuals(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def source(self, name: str, data: bytes | str) -> Path:
        path = self.sources / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_bytes(data)
        return path

    def test_import_text_search_cite_read_and_remove(self) -> None:
        source = self.source(
            "generator.txt",
            "Generator maintenance\nChange the oil every 50 hours.\nCheck the air filter too.\n",
        )
        imported = self.manuals.import_manual(source)
        self.assertTrue(imported["ok"])
        self.assertEqual(imported["title"], "generator")
        self.assertEqual(imported["source"], "generator.txt")
        self.assertEqual(imported["source_type"], "text")
        self.assertEqual(imported["suffix"], ".txt")
        self.assertEqual(imported["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertTrue(imported["imported_at"].endswith("Z"))
        self.assertTrue(imported["path"].startswith("manuals/originals/m-"))
        stored = self.root / imported["path"]
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), source.read_bytes())
        listed = self.manuals.list_manuals()
        self.assertEqual([item["id"] for item in listed], [imported["id"]])

        hits = self.manuals.search_manuals("change the oil", limit=5)
        self.assertTrue(hits)
        hit = hits[0]
        self.assertEqual(hit["id"], imported["id"])
        self.assertEqual(hit["title"], "generator")
        self.assertEqual(hit["path"], imported["path"])
        self.assertIn("generator.txt", hit["source_name"])
        self.assertEqual(hit["line"], 2)
        self.assertIsNone(hit["page"])
        self.assertIsNone(hit["section"])
        self.assertIn("oil", hit["snippet"])
        self.assertIn("line 2", hit["citation"])

        read = self.manuals.read_manual(hit, offset=1, limit=2)
        self.assertEqual([line["line"] for line in read["lines"]], [1, 2])
        self.assertIn("1| Generator maintenance", read["text"])
        self.assertIn("2| Change the oil every 50 hours.", read["text"])
        page = self.manuals.read_manual(imported["id"], offset=2, limit=1)
        self.assertEqual(page["text"], "2| Change the oil every 50 hours.")

        removed = self.manuals.remove_manual(imported["id"])
        self.assertTrue(removed["ok"])
        self.assertEqual(self.manuals.list_manuals(), [])
        self.assertEqual(self.manuals.search_manuals("oil"), [])
        self.assertFalse(stored.exists())
        with self.assertRaises(ManualError):
            self.manuals.read_manual(imported["id"])

    def test_markdown_section_citation(self) -> None:
        source = self.source(
            "repair.md",
            "# Fuel system\n\nCheck the fuel filter every season.\n\n## Cooling\nClean the radiator fins.\n",
        )
        imported = self.manuals.import_manual(source, title="Engine Notes")
        hits = self.manuals.search_manuals("radiator fins")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["section"], "Cooling")
        self.assertIn("section: Cooling", hits[0]["citation"])
        self.assertEqual(hits[0]["title"], "Engine Notes")
        self.assertIsNone(hits[0]["page"])
        self.assertTrue(self.manuals.search_manuals("fuel filter"))

    def test_html_sections_and_scripts_are_stripped(self) -> None:
        source = self.source(
            "solar.html",
            "<html><head><title>Solar Guide</title><style>.hidden{color:red}</style></head>"
            "<body><h1>Wiring</h1><p>Disconnect the battery before work.</p>"
            "<script>steal_secret()</script><p>Use a fuse on the positive wire.</p></body></html>",
        )
        imported = self.manuals.import_manual(source)
        self.assertEqual(imported["source_type"], "html")
        hits = self.manuals.search_manuals("disconnect battery")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["section"], "Wiring")
        self.assertEqual(self.manuals.search_manuals("steal_secret"), [])
        read = self.manuals.read_manual(imported["id"], offset=1, limit=100)
        self.assertNotIn("steal_secret", read["text"])
        self.assertNotIn("color:red", read["text"])
        self.assertIn("Disconnect the battery before work.", read["text"])

    def test_epub_import_citations_and_safe_parsing(self) -> None:
        epub = self.sources / "field.epub"
        _make_epub(
            epub,
            [
                (
                    "chapter1.xhtml",
                    "<html><head><title>Solar Guide</title></head><body>"
                    "<h1>Panel Mounting</h1><p>Use four stainless bolts for the solar panel.</p>"
                    "<script>alert(1)</script></body></html>",
                ),
                (
                    "chapter2.xhtml",
                    "<html><body><h1>Battery Bank</h1><p>Keep the battery bank ventilated.</p></body></html>",
                ),
            ],
        )
        imported = self.manuals.import_manual(epub, title="Solar EPUB")
        self.assertEqual(imported["source_type"], "epub")
        hits = self.manuals.search_manuals("stainless bolts")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["section"], "Panel Mounting")
        self.assertEqual(hits[0]["title"], "Solar EPUB")
        self.assertIn("section: Panel Mounting", hits[0]["citation"])
        read = self.manuals.read_manual(imported["id"], offset=1, limit=100)
        self.assertIn("solar panel", read["text"])
        self.assertIn("Battery Bank", read["text"])
        self.assertNotIn("alert", read["text"])

    def test_epub_unsafe_archive_refusals(self) -> None:
        traversal = self.sources / "traversal.epub"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../evil.xhtml", "<p>bad</p>")
            archive.writestr("mimetype", "application/epub+zip")
        with self.assertRaises(ManualError) as ctx:
            self.manuals.import_manual(traversal)
        self.assertIn("unsafe path", str(ctx.exception))

        bomb = self.sources / "bomb.epub"
        with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("OEBPS/big.xhtml", "A" * 1_000_000)
        with self.assertRaises(ManualError) as ctx:
            self.manuals.import_manual(bomb)
        self.assertIn("zip bomb", str(ctx.exception))

        not_zip = self.source("broken.epub", b"not a zip file")
        with self.assertRaises(ManualError) as ctx:
            self.manuals.import_manual(not_zip)
        self.assertIn("not a valid zip", str(ctx.exception))

    def test_pdf_import_when_pdftotext_is_present(self) -> None:
        if not pdftotext_available():
            self.skipTest("pdftotext is not installed on this machine")
        source = self.sources / "generator.pdf"
        _make_pdf(source, "Generator oil change every 50 hours")
        imported = self.manuals.import_manual(source, title="Generator PDF")
        self.assertEqual(imported["source_type"], "pdf")
        hits = self.manuals.search_manuals("oil change")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["page"], 1)
        self.assertIn("page 1", hits[0]["citation"])
        read = self.manuals.read_manual(hits[0], limit=20)
        self.assertIn("Generator oil change", read["text"])

    def test_pdf_without_extractor_gives_clear_error_and_changes_nothing(self) -> None:
        source = self.source("manual.pdf", b"%PDF-1.4\nfake")
        with mock.patch("offgrid.manuals._find_pdftotext", return_value=None):
            with self.assertRaises(ManualError) as ctx:
                self.manuals.import_manual(source)
        self.assertIn("pdftotext", str(ctx.exception))
        self.assertEqual(self.manuals.list_manuals(), [])

    def test_refuses_symlink_oversize_binary_and_unsupported(self) -> None:
        target = self.source("real.txt", "boil water for one minute")
        link = self.sources / "link.txt"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(ManualError) as ctx:
                self.manuals.import_manual(link)
            self.assertIn("symbolic links", str(ctx.exception))

        small_limit = Manuals(self.root, max_source_bytes=10)
        with self.assertRaises(ManualError) as ctx:
            small_limit.import_manual(target)
        self.assertIn("too large", str(ctx.exception))

        binary = self.source("garbage.txt", b"\x00\x01\x02\x03\x04\xff\xfe")
        with self.assertRaises(ManualError):
            self.manuals.import_manual(binary)

        unsupported = self.source("program.exe", b"hello")
        with self.assertRaises(ManualError) as ctx:
            self.manuals.import_manual(unsupported)
        self.assertIn("unsupported manual format", str(ctx.exception))

        empty = self.source("empty.txt", b"")
        with self.assertRaises(ManualError):
            self.manuals.import_manual(empty)

        with self.assertRaises(ManualError):
            self.manuals.import_manual("")

    def test_traversal_ids_and_bad_inputs_are_refused(self) -> None:
        source = self.source("safe.txt", "safe text")
        imported = self.manuals.import_manual(source, title="  Safe\x00 Title  ")
        self.assertEqual(imported["title"], "Safe Title")
        for bad in ("../outside.txt", "manuals/originals/x.txt", "", "not-an-id"):
            with self.assertRaises(ManualError):
                self.manuals.read_manual(bad)
            with self.assertRaises(ManualError):
                self.manuals.remove_manual(bad)
        with self.assertRaises(ManualError):
            self.manuals.read_manual(imported["id"], offset=True)
        with self.assertRaises(ManualError):
            self.manuals.read_manual("m-000000000000")

    def test_library_index_and_search_ignore_manual_internals(self) -> None:
        source = self.source("valve.txt", "Close the main valve before repair.")
        imported = self.manuals.import_manual(source)
        library = Library(self.root)
        entries = library.index()["entries"]
        self.assertFalse(any(item["path"].startswith("manuals/") for item in entries))
        self.assertEqual(library.stats()["files"], 0)
        self.assertEqual(library.search("main valve"), [])
        with self.assertRaises(ValueError):
            library.read(imported["path"])
        with self.assertRaises(ValueError):
            library.save_text("manuals/originals/other.txt", "no")
        # The public Library helpers delegate to the same manuals store.
        hits = library.search_manuals("main valve")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], imported["id"])
        self.assertEqual(len(library.list_manuals()), 1)

    def test_search_and_read_use_no_network(self) -> None:
        source = self.source("notes.txt", "Filter creek water before boiling it.")
        with mock.patch.object(
            urllib.request, "urlopen", side_effect=AssertionError("network used")
        ):
            imported = self.manuals.import_manual(source)
            hits = self.manuals.search_manuals("creek water")
            self.assertTrue(hits)
            self.assertTrue(self.manuals.read_manual(imported["id"])["text"])

    def test_manual_limit(self) -> None:
        limited = Manuals(self.root, max_manuals=1)
        limited.import_manual(self.source("one.txt", "first manual text"))
        with self.assertRaises(ManualError):
            limited.import_manual(self.source("two.txt", "second manual text"))


if __name__ == "__main__":
    unittest.main()
