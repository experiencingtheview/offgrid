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
from typing import Any, Callable, Dict, List, Sequence, Tuple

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

_GENERATED_TEXT = (
    "Generated locally on this computer. Nothing was uploaded, sent or published."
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


def text_header(title: str, rule_width: int, intro: str, *details: str) -> List[str]:
    """Return the shared title block for a plain-text printable copy."""
    return [title, "=" * rule_width, "", intro, _GENERATED_TEXT, "", *details]


def html_header(title: str, intro: str, *details: str) -> List[str]:
    """Return the shared title block for an HTML printable copy."""
    return [
        f"<h1>{html_escape(title)}</h1>",
        f'<p class="generated">{html_escape(intro)} {html_escape(_GENERATED_TEXT)}</p>',
        *details,
    ]


def text_note_sections(sections: Sequence[Tuple[str, str]]) -> List[str]:
    """Return blank-line-separated label and body sections for plain text."""
    lines: List[str] = []
    for label, body in sections:
        lines.extend(["", f"{label}:", body])
    return lines


def html_note_sections(sections: Sequence[Tuple[str, str]]) -> List[str]:
    """Return heading and note-paragraph HTML for shared footer sections."""
    parts: List[str] = []
    for label, body in sections:
        parts.append(f"<h2>{html_escape(label)}</h2>")
        parts.append(f'<p class="note">{html_escape(body)}</p>')
    return parts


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


def export_printable_copy(
    out_path: Any,
    *,
    fmt: Any,
    error_cls: Any,
    refused_cls: Any,
    render_text: Callable[[], str],
    render_html: Callable[[], str],
    log: Callable[..., Any],
    log_title: str,
    subject: str,
    limits: str,
    privacy_note: str,
) -> Dict[str, Any]:
    """Write one local copy, log it and return the shared export result."""
    label = normalize_format(fmt, error_cls)
    body = render_text() if label == "text" else render_html()
    info = write_export(
        out_path,
        body,
        fmt=label,
        error_cls=error_cls,
        refused_cls=refused_cls,
    )
    log(
        "action",
        log_title,
        str(info["path"]),
        format=label,
        bytes=info["bytes"],
    )
    return {
        "ok": True,
        "path": info["path"],
        "format": label,
        "bytes": info["bytes"],
        "uploaded": False,
        "message": f"Exported {label} {subject} to {info['path']}. Nothing was uploaded or sent.",
        "limits": limits,
        "privacy_note": privacy_note,
    }


__all__ = [
    "ALLOWED_FORMATS",
    "LOCAL_NOTE",
    "PRINT_CSS",
    "export_printable_copy",
    "html_document",
    "html_escape",
    "html_header",
    "html_note_sections",
    "normalize_format",
    "text_header",
    "text_note_sections",
    "write_export",
]
