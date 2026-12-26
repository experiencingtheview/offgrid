"""Small local printable export helpers for household field records.

This module writes a self-contained plain-text or HTML file to a path the
owner chooses.  It never uploads, sends, prints or publishes anything, and the
HTML has no scripts, forms, remote fonts or network calls.  Callers must pass
text that is already escaped through ``html_escape`` where it comes from a
saved record.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict

from .path_safety import is_link_like

ALLOWED_FORMATS = ("text", "html")

PRINT_CSS = """\
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; padding: 24px; background: #fff; color: #111;
           font: 12pt/1.45 Georgia, "Times New Roman", serif; }
    main { max-width: 820px; margin: 0 auto; }
    h1 { margin: 0 0 8px; font-size: 24pt; line-height: 1.1; }
    h2 { margin: 22px 0 8px; font-size: 16pt; line-height: 1.2; }
    h3 { margin: 14px 0 4px; font-size: 13pt; line-height: 1.2; }
    p { margin: 0 0 8px; }
    ul { margin: 0 0 10px; padding-left: 22px; }
    li { margin: 0 0 8px; }
    .generated { color: #333; font: 9.5pt/1.35 Arial, sans-serif; }
    .note { color: #222; font: 10.5pt/1.4 Arial, sans-serif; }
    .item { break-inside: avoid; page-break-inside: avoid; margin: 0 0 16px; }
    pre { margin: 4px 0 8px; padding: 0; white-space: pre-wrap;
          overflow-wrap: anywhere; font: inherit; }
    footer { border-top: 1px solid #777; margin-top: 24px; padding-top: 9px;
             color: #333; font: 8.5pt/1.4 Arial, sans-serif; }
    @media print {
      body { margin: 0.5in; padding: 0; }
      a { color: inherit; text-decoration: none; }
      .item { break-inside: avoid; page-break-inside: avoid; }
    }
"""

LOCAL_NOTE = (
    "Generated locally on this computer from local OffGrid data. Nothing was "
    "uploaded, sent or published. Check official sources and local services "
    "for important decisions."
)


def html_escape(value: Any) -> str:
    """Escape saved text for HTML text content."""
    return html.escape(str(value if value is not None else ""), quote=True)


def normalize_format(value: Any, error_cls: Any) -> str:
    """Return 'text' or 'html', or raise the caller's input error."""
    label = str(value or "").strip().lower() or "text"
    if label not in ALLOWED_FORMATS:
        raise error_cls("format must be text or html")
    return label


def html_document(title: str, body: str) -> str:
    """Wrap escaped body HTML in a self-contained printable document."""
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>{html_escape(title)}</title>\n"
        "  <style>\n"
        f"{PRINT_CSS}"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        f"{body.rstrip()}\n"
        f'<footer><p>{html_escape(LOCAL_NOTE)}</p></footer>\n'
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def write_export(
    out_path: Any,
    body: str,
    *,
    fmt: Any,
    error_cls: Any,
    refused_cls: Any,
) -> Dict[str, Any]:
    """Validate a local output path and write a new file without overwrite."""
    raw = str(out_path or "").strip()
    if not raw:
        raise error_cls("give a local output file with --out PATH")
    if "\x00" in raw:
        raise error_cls("the output path is not valid")
    label = normalize_format(fmt, error_cls)
    target = Path(raw).expanduser()
    if is_link_like(target):
        raise error_cls("the output file must not be a symbolic link")
    if not target.parent.is_dir():
        raise error_cls(f"the output parent folder was not found: {target.parent}")
    if target.exists():
        raise refused_cls(
            "that output file already exists. Choose a new path; nothing was overwritten or deleted."
        )
    data = body.encode("utf-8")
    try:
        with target.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise refused_cls(
            "that output file already exists. Choose a new path; nothing was overwritten or deleted."
        ) from None
    except OSError as exc:
        raise error_cls("the printable copy could not be written: " + str(exc)) from None
    return {"path": str(target), "format": label, "bytes": len(data)}


__all__ = [
    "ALLOWED_FORMATS",
    "LOCAL_NOTE",
    "PRINT_CSS",
    "html_document",
    "html_escape",
    "normalize_format",
    "write_export",
]
