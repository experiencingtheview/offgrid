"""Printable, plain-language quickstart for people new to OffGrid.

Everything here is local and stdlib-only. The text and HTML are built from the
data below so the terminal guide (``offgrid home guide``) and the printable
page cannot drift apart. The HTML has no JavaScript, no remote fonts and no
external links, so it prints or opens offline on any machine.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

TITLE = "OffGrid Quickstart"
TAGLINE = "A free, local helper that works offline."

INTRO = (
    "OffGrid is free and open source. It starts small on one computer. "
    "You can grow the same local core from one room to a home, farm, "
    "business, motorhome, village or convoy."
)

FOOTER = (
    "OffGrid is free and open source (MIT licence). Bad news comes first. "
    "A feature is marked planned until it has code, tests, limits and instructions."
)


@dataclass(frozen=True)
class Step:
    """One numbered step: a short title and plain-language lines."""

    title: str
    lines: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Section:
    """One section of the quickstart."""

    key: str
    heading: str
    intro: str = ""
    steps: Tuple[Step, ...] = ()
    bullets: Tuple[str, ...] = ()


SECTIONS: Tuple[Section, ...] = (
    Section(
        key="about",
        heading="What OffGrid is",
        intro=(
            "OffGrid is a local coding and knowledge helper. It runs on your "
            "own machine and uses a local model when available. It needs no "
            "account, no API key and no cloud service."
        ),
        bullets=(
            "Ask it to do a task, or ask a question. It should do the task first, then give an honest answer.",
            "It can keep notes, search an offline library, check local security and record local incidents.",
            "Some hardware features are not built yet. The screen says planned when a feature is not active.",
        ),
    ),
    Section(
        key="start",
        heading="Start in seven steps",
        steps=(
            Step(
                "Open OffGrid.",
                (
                    "macOS: double-click OffGrid.command. Windows: double-click OffGrid.bat. "
                    "Linux: open a terminal in the folder and run ./OffGrid.sh.",
                    "If OffGrid is on your desktop, double-click the OffGrid shortcut.",
                    "A terminal window may open. Keep it open while you use OffGrid.",
                ),
            ),
            Step(
                "Talk to it or use the menu.",
                (
                    "Type a question or task. Example: \"Help me plan a small garden.\"",
                    "In a terminal, run offgrid chat. For a one-time job, run offgrid run \"task\".",
                    "Do you prefer numbers? Run offgrid home menu and type a number. Type 0 to close.",
                    "New here? Run offgrid home welcome for a short guided tour. It asks your place and name. Type 0 to stop at any time.",
                ),
            ),
            Step(
                "Choose your place.",
                (
                    "Run offgrid home setup --profile room. Other profiles are motorhome, "
                    "property, business, farm, village and convoy. Add --name \"My place\" if you like.",
                    "Setup only saves a local plan. It does not turn on any camera, drone, microphone or controller.",
                    "In offgrid home menu, choose 3 to set up or change your place.",
                ),
            ),
            Step(
                "Add offline knowledge.",
                (
                    "With internet, run python3 scripts/fetch_library.py --get survival coding "
                    "to download open reference collections. This is a manual step.",
                    "Add the built-in starter guides offline with offgrid library guides --install.",
                    "In offgrid home menu, choose 2 to search the offline library.",
                ),
            ),
            Step(
                "Check your local helper.",
                (
                    "Run offgrid doctor to check the model and setup.",
                    "Run offgrid security review to check local security.",
                    "If a key may have leaked, run offgrid security rotate. It replaces local keys, clears peer links and paired devices, and arms decoy keys. Friends must re-link; running servers load new keys without a restart.",
                    "Run offgrid home to see the plain home screen.",
                ),
            ),
            Step(
                "Record an incident or clip when you need to.",
                (
                    "Run offgrid home record camera motion \"What happened\" --clip clip.mp4. "
                    "You can use any source label, such as manual, sensor or camera.",
                    "Run offgrid home camera check to test for ffmpeg, then offgrid home camera watch to save local frame-change motion as incidents. It does not recognize people, animals or threats.",
                    "Run offgrid home incidents to read them. Run offgrid home pin ID to keep clips. "
                    "Unpinned clips cycle under the stored size and age limits.",
                    "Sharing is off by default. It needs system opt-in and an explicit request for each incident.",
                ),
            ),
            Step(
                "Get help.",
                (
                    "Run offgrid home guide to show this guide again. "
                    "Print it with offgrid home guide --html > offgrid-quickstart.html.",
                    "Run offgrid home welcome for the guided first-run tour again.",
                    "Run offgrid demo --no-color to check the install without a model. "
                    "See docs/TROUBLESHOOTING.md for common fixes.",
                    "If a message is unclear, ask OffGrid to explain it simply.",
                ),
            ),
        ),
    ),
    Section(
        key="ready",
        heading="Ready now in this build",
        bullets=(
            "Code and chat: multi-agent runs, chat, tests and honest reports.",
            "Offline library and memory: search with sources; new lessons wait for review; flagged lessons go to quarantine.",
            "Place plan, plain home screen and numbered menu for a room through to a convoy.",
            "Local security: review changed files, watch connection changes, encrypt files or folders, rotate keys in one action (clears peer links and paired devices), arm decoy keys, and lock down if a decoy is used. Running hub, sync, fleet and pairing servers load new keys without a restart.",
            "Local evidence ledger: record incidents and clips, pin clips, cycle old clips, and export explicitly to a local folder.",
            "Local camera motion capture: offgrid home camera check and watch use ffmpeg and a local camera to spot frame changes and save incidents in the local ledger. It does not recognize people, animals or threats.",
            "Phone or laptop pairing on your local network: one-time codes, a phone browser page, alerts, a local dictation inbox and opt-in clip downloads. It uses unencrypted local HTTP, so use only a network you trust.",
            "Guided first-run tour with offgrid home welcome.",
            "Opt-in local wake-word voice call: offgrid voice call --enable-voice uses a configurable wake word (default hey offgrid) and a deterministic simulated audio backend that needs no microphone, then records exchanges in a private local log. Real microphone capture needs hardware validation.",
            "Idle-gated maintenance: offgrid maintain --improve --idle-only skips improvement work while you are active.",
            "Read replies aloud with a voice already on your machine (--speak). No cloud text-to-speech.",
            "Sync and hub mesh with friends: explicit opt-in, scanned incoming lessons, signed and sealed messages.",
            "Starter guides for repair habits, mechanical and electrical safety, agriculture, building, landscaping, sciences and comfort.",
        ),
    ),
    Section(
        key="planned",
        heading="Planned, not active yet",
        intro="These are not switched on in this build. Do not rely on them.",
        bullets=(
            "Cameras with smart recognition and automatic capture into the evidence ledger. Frame-change motion capture is ready, but no recognition is built.",
            "Local drones with lights, tracking, wildlife deterrence and road survey hardware.",
            "Automatic greenhouse and equipment control. Advice from local readings is not hardware control.",
            "Real microphone capture and hardware validation for wake-word voice calls. The opt-in software flow with a simulated backend is ready; real microphone audio is not tested in this build.",
            "A native phone or laptop app, push notifications and encrypted pairing links. The pairing page runs in a phone browser over local HTTP.",
            "A guided desktop first-run wizard and local voice guidance.",
        ),
    ),
    Section(
        key="local",
        heading="Local and private rules",
        bullets=(
            "No telemetry, no account and no hidden upload.",
            "Network tools, sync, hub, online research and downloads run only when you start or schedule them.",
            "Local state lives in the private .offgrid folder. On Linux and macOS, OffGrid sets owner-only permissions.",
            "A remote friend or hub cannot control your shell, camera, drone, greenhouse or agent.",
            "Footage cycles locally under your limits. Saving clips, pinning incidents and sharing are explicit choices.",
            "Camera motion capture stays local and does not recognize people, animals or threats. It does not control a camera, light or drone.",
            "Phone pairing uses token-protected access on your local network with no remote shell or control. Use it only on a network you trust.",
            "Voice mode is opt-in and local only: no cloud audio. The simulated backend needs no microphone; real microphone capture needs hardware validation and its transcript log stays private.",
            "Physical tools are not weapons. Follow local law, show why an alert fired, and never treat recognition as proof of a threat.",
            "On a vehicle, the driver makes the final decision. A clearance estimate is advice, not a guarantee.",
            "Key rotation replaces local keys, clears trusted links and paired devices, and cannot erase copies already taken or change a friend's device.",
        ),
    ),
    Section(
        key="honesty",
        heading="The honesty promise",
        bullets=(
            "Do the task you ask for, then give the honest take.",
            "Bad news comes first and plainly. A joke or comfort line never hides a fact or invents good news.",
            "When OffGrid does not know, it should say so instead of guessing.",
            "Planned features stay marked planned until they have code, tests, limits and instructions.",
        ),
    ),
    Section(
        key="help",
        heading="Where to get help",
        bullets=(
            "offgrid home welcome - short guided first-run tour. Type 0 at any step to stop.",
            "offgrid home guide - show this plain guide.",
            "offgrid home guide --html > offgrid-quickstart.html - make a printable copy. Open it in a browser and print.",
            "offgrid home menu - numbered choices for chat, library, setup, security, incidents, limits, pairing and camera checks.",
            "offgrid home pair status and offgrid home camera check - check local pairing and camera tools.",
            "offgrid voice status and offgrid voice log - check the opt-in local wake-word voice call and its private log.",
            "offgrid doctor and offgrid demo --no-color - check the model, setup and install.",
            "Set NO_COLOR=1 or add --no-color to any command to turn off colour. Pipes already have no colour.",
            "docs/TROUBLESHOOTING.md and docs/MISSION.md - common fixes and the staged roadmap.",
            "docs/ACCESSIBILITY.md - what is easy to use now and what still needs work.",
        ),
    ),
)


def quickstart_text() -> str:
    """Return the plain-text quickstart for terminals and pipes."""
    lines = [TITLE, "=" * len(TITLE), TAGLINE, "", INTRO, ""]
    for section in SECTIONS:
        lines.append(section.heading)
        lines.append("-" * len(section.heading))
        if section.intro:
            lines.append(section.intro)
            lines.append("")
        if section.steps:
            for number, step in enumerate(section.steps, 1):
                lines.append(f"{number}. {step.title}")
                for line in step.lines:
                    lines.append(f"   {line}")
                lines.append("")
        for bullet in section.bullets:
            lines.append(f"- {bullet}")
        lines.append("")
    lines.append(FOOTER)
    return "\n".join(lines).rstrip() + "\n"


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _html_list(items: Tuple[str, ...], tag: str) -> str:
    if not items:
        return ""
    rendered = "\n".join(f"      <li>{_esc(item)}</li>" for item in items)
    return f"    <{tag}>\n{rendered}\n    </{tag}>"


def quickstart_html(extra: str = "") -> str:
    """Return a self-contained, printable, accessible HTML page.

    ``extra`` is optional local plain text. It is escaped with
    :func:`html.escape`, so a note that contains markup cannot inject tags
    or scripts.
    """
    body: list[str] = []
    for section in SECTIONS:
        heading_id = f"sec-{section.key}"
        parts = [f'  <section aria-labelledby="{_esc(heading_id)}">']
        parts.append(f'    <h2 id="{_esc(heading_id)}">{_esc(section.heading)}</h2>')
        if section.intro:
            parts.append(f"    <p>{_esc(section.intro)}</p>")
        if section.steps:
            parts.append("    <ol class=\"steps\">")
            for step in section.steps:
                parts.append("      <li>")
                parts.append(f"        <strong>{_esc(step.title)}</strong>")
                for line in step.lines:
                    parts.append(f"        <p>{_esc(line)}</p>")
                parts.append("      </li>")
            parts.append("    </ol>")
        if section.bullets:
            parts.append(_html_list(section.bullets, "ul"))
        parts.append("  </section>")
        body.append("\n".join(parts))

    extra_html = ""
    if extra and str(extra).strip():
        extra_html = (
            '\n  <p class="note"><strong>Local note:</strong> '
            f"{_esc(str(extra).strip())}</p>"
        )

    sections_html = "\n".join(body)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{_esc(TITLE)}</title>
<style>
  :root {{
    color-scheme: light;
    --ink: #111111;
    --paper: #ffffff;
    --soft: #f3f3f3;
    --line: #444444;
    --accent: #0b3d2e;
  }}
  * {{ box-sizing: border-box; }}
  html {{ background: var(--paper); }}
  body {{
    margin: 0 auto;
    padding: 1.5rem 1.25rem 2rem;
    max-width: 70ch;
    color: var(--ink);
    background: var(--paper);
    font-family: Arial, Helvetica, sans-serif;
    font-size: 18px;
    line-height: 1.5;
  }}
  header {{
    border-bottom: 3px solid var(--line);
    padding-bottom: 0.75rem;
    margin-bottom: 1rem;
  }}
  h1 {{ font-size: 2rem; line-height: 1.15; margin: 0 0 0.35rem; }}
  h2 {{ font-size: 1.35rem; line-height: 1.25; margin: 1.35rem 0 0.5rem; }}
  p {{ margin: 0.4rem 0 0.7rem; }}
  .tagline {{ font-size: 1.1rem; font-weight: 700; margin-bottom: 0.25rem; }}
  ul, ol {{ margin: 0.35rem 0 0.8rem; padding-left: 1.5rem; }}
  li {{ margin: 0.3rem 0; }}
  .steps li {{ margin-bottom: 0.55rem; }}
  .steps strong {{ display: block; }}
  .steps p {{ margin: 0.15rem 0 0; }}
  .note {{
    border: 2px solid var(--line);
    padding: 0.7rem 0.9rem;
    margin-top: 1rem;
    background: var(--soft);
  }}
  footer {{
    border-top: 2px solid var(--line);
    margin-top: 1.25rem;
    padding-top: 0.65rem;
    font-size: 0.95rem;
  }}
  @page {{ margin: 12mm; }}
  @media print {{
    body {{
      max-width: none;
      padding: 0;
      font-size: 11pt;
      line-height: 1.35;
      color: #000000;
      background: #ffffff;
    }}
    h1 {{ font-size: 18pt; }}
    h2 {{ font-size: 12.5pt; margin: 0.7rem 0 0.25rem; page-break-after: avoid; }}
    section, li, .note {{ page-break-inside: avoid; }}
    .note {{ background: transparent; }}
    ul, ol {{ margin-bottom: 0.45rem; }}
    footer {{ margin-top: 0.7rem; font-size: 9pt; }}
  }}
</style>
</head>
<body>
<main>
  <header>
    <h1>{_esc(TITLE)}</h1>
    <p class="tagline">{_esc(TAGLINE)}</p>
    <p>{_esc(INTRO)}</p>
  </header>
{sections_html}{extra_html}
  <footer>
    <p>{_esc(FOOTER)}</p>
  </footer>
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# deterministic, offline accessibility checks for the printable page
# ---------------------------------------------------------------------------

ACCESSIBILITY_NOTE = (
    "Deterministic local checks on this HTML string only. This is not a "
    "screen-reader test, a certification or a real-user trial."
)
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_VAR_RE = re.compile(r"--([A-Za-z0-9_-]+)\s*:\s*([^;]+);")
_ROOT_RE = re.compile(r":root\s*\{([^}]*)\}", re.DOTALL)
_ACTIVE_TAGS = ("<script", "<iframe", "<object", "<embed", "<form", "<link")


def _parse_hex(value: object) -> Optional[Tuple[float, float, float]]:
    text = str(value or "").strip()
    if not _HEX_RE.match(text):
        return None
    digits = text[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    try:
        return tuple(int(digits[index : index + 2], 16) / 255.0 for index in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def _relative_luminance(rgb: Tuple[float, float, float]) -> float:
    def channel(value: float) -> float:
        if value <= 0.04045:
            return value / 12.92
        return ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(foreground: str, background: str) -> Optional[float]:
    """Return the WCAG contrast ratio for two hex colours, or None."""
    front = _parse_hex(foreground)
    back = _parse_hex(background)
    if front is None or back is None:
        return None
    light = _relative_luminance(front)
    dark = _relative_luminance(back)
    if light < dark:
        light, dark = dark, light
    return (light + 0.05) / (dark + 0.05)


def _style_text(html_text: str) -> str:
    match = re.search(r"<style[^>]*>(.*?)</style>", html_text, re.IGNORECASE | re.DOTALL)
    return match.group(1) if match else ""


def _css_variables(css: str) -> Dict[str, str]:
    variables: Dict[str, str] = {}
    for block in _ROOT_RE.finditer(css):
        for match in _VAR_RE.finditer(block.group(1)):
            variables[match.group(1).strip()] = match.group(2).strip()
    return variables


def _contrast_pairs(variables: Dict[str, str]) -> List[Tuple[str, str, str]]:
    """Foreground/background pairs taken from the page's CSS variables."""
    pairs: List[Tuple[str, str, str]] = []
    ink = variables.get("ink", "")
    paper = variables.get("paper", "")
    soft = variables.get("soft", "")
    accent = variables.get("accent", "")
    if ink and paper:
        pairs.append(("ink on paper", ink, paper))
    if ink and soft:
        pairs.append(("ink on soft", ink, soft))
    if accent and paper:
        pairs.append(("accent on paper", accent, paper))
        pairs.append(("paper on accent", paper, accent))
    background_words = ("bg", "background", "surface", "panel", "page", "card", "note")
    for name, value in sorted(variables.items()):
        if name in ("ink", "paper", "soft", "line", "accent"):
            continue
        if any(word in name.lower() for word in background_words):
            if ink:
                pairs.append((f"ink on {name}", ink, value))
        elif paper:
            pairs.append((f"{name} on paper", value, paper))
    return pairs


def accessibility_report(html_text: Optional[str] = None) -> Dict[str, Any]:
    """Check the printable quickstart HTML without any network or execution.

    The report is deterministic and local. It checks document structure,
    self-contained rules, base text size, CSS variables and WCAG contrast for
    the colour pairs the page defines. It cannot replace testing with a screen
    reader and real users.
    """
    text = quickstart_html() if html_text is None else str(html_text)
    lowered = text.lower()
    css = _style_text(text)
    variables = _css_variables(css)
    checks: List[Dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add(
        "doctype",
        lowered.lstrip().startswith("<!doctype html>"),
        "starts with <!DOCTYPE html>" if lowered.lstrip().startswith("<!doctype html>") else "missing HTML doctype",
    )
    lang_ok = re.search(r"<html[^>]*\blang\s*=\s*[\"']en[\"']", lowered) is not None
    add("language", lang_ok, 'html lang="en"' if lang_ok else "missing lang=\"en\" on html")
    charset_ok = re.search(r"<meta[^>]*charset\s*=\s*[\"']?utf-8", lowered) is not None
    add("charset", charset_ok, "UTF-8 meta charset" if charset_ok else "missing UTF-8 charset")
    viewport_ok = re.search(r"<meta[^>]*name\s*=\s*[\"']viewport[\"']", lowered) is not None
    add("viewport", viewport_ok, "viewport meta present" if viewport_ok else "missing viewport meta")
    title_match = re.search(r"<title>\s*([^<]*\S[^<]*)</title>", text, re.IGNORECASE)
    add(
        "title",
        title_match is not None and bool(title_match.group(1).strip()),
        "non-empty title" if title_match else "missing title",
    )

    h1_count = len(re.findall(r"<h1[\s>]", lowered))
    add("single_h1", h1_count == 1, f"{h1_count} h1 heading(s); need 1")
    h2_count = len(re.findall(r"<h2[\s>]", lowered))
    missing_sections: List[str] = []
    for section in SECTIONS:
        heading = html.escape(section.heading, quote=True).lower()
        if (
            f'id="sec-{section.key.lower()}"' not in lowered
            or f'aria-labelledby="sec-{section.key.lower()}"' not in lowered
            or heading not in lowered
        ):
            missing_sections.append(section.key)
    h2_ok = h2_count == len(SECTIONS) and not missing_sections
    add(
        "h2_sections",
        h2_ok,
        f"{h2_count} h2 heading(s); need {len(SECTIONS)}"
        + ("; missing " + ", ".join(missing_sections) if missing_sections else ""),
    )

    header_ok = lowered.count("<header") == 1 and lowered.count("<main") == 1 and lowered.count("<footer") == 1
    add("landmarks", header_ok, "one header, main and footer" if header_ok else "expected one header, main and footer")
    step_sections = sum(1 for section in SECTIONS if section.steps)
    bullet_sections = sum(1 for section in SECTIONS if section.bullets)
    ol_count = len(re.findall(r"<ol[\s>]", lowered))
    ul_count = len(re.findall(r"<ul[\s>]", lowered))
    lists_ok = ol_count >= step_sections and ul_count >= bullet_sections
    add(
        "semantic_lists",
        lists_ok,
        f"{ol_count} ordered and {ul_count} unordered list(s); need at least {step_sections} and {bullet_sections}",
    )

    found_active = [tag for tag in _ACTIVE_TAGS if tag in lowered]
    add(
        "no_active_content",
        not found_active,
        "no scripts, frames, forms or linked files" if not found_active else "found: " + ", ".join(found_active),
    )
    external = "http://" in lowered or "https://" in lowered
    protocol_relative = re.search(r"(?:href|src)\s*=\s*[\"']?\s*//", lowered) is not None
    linked = re.search(r"\b(?:href|src)\s*=", lowered) is not None
    urls_ok = not (external or protocol_relative or linked)
    detail = "no links, sources or remote URLs"
    if external:
        detail = "contains an http(s) URL"
    elif protocol_relative:
        detail = "contains a protocol-relative link"
    elif linked:
        detail = "contains a href or src attribute"
    add("no_external_urls", urls_ok, detail)

    remote_css = [token for token in ("@import", "url(", "@font-face") if token in lowered]
    add(
        "no_remote_css",
        not remote_css,
        "no imports, fonts or url() in CSS" if not remote_css else "found: " + ", ".join(remote_css),
    )

    print_ok = "@media print" in lowered and "@page" in lowered
    add("print_css", print_ok, "print media and page rules present" if print_ok else "missing print CSS or @page")

    body_match = re.search(r"\bbody\s*\{([^}]*)\}", css, re.DOTALL)
    base_size: Optional[float] = None
    if body_match:
        size_match = re.search(r"font-size\s*:\s*([0-9.]+)px", body_match.group(1), re.IGNORECASE)
        if size_match:
            try:
                base_size = float(size_match.group(1))
            except ValueError:
                base_size = None
    pixel_sizes: List[float] = []
    for raw_size in re.findall(r"font-size\s*:\s*([0-9.]+)px", css, re.IGNORECASE):
        try:
            pixel_sizes.append(float(raw_size))
        except ValueError:
            continue
    size_ok = base_size is not None and base_size >= 18 and all(size >= 18 for size in pixel_sizes)
    add(
        "base_font_size",
        size_ok,
        f"body base size {base_size}px; all px sizes {pixel_sizes}"
        if base_size is not None
        else "no px base font size found on body",
    )

    required_vars = ("ink", "paper")
    missing_vars = [name for name in required_vars if name not in variables]
    invalid_vars = [
        name
        for name in required_vars
        if name in variables and _parse_hex(variables[name]) is None
    ]
    vars_ok = not missing_vars and not invalid_vars
    add(
        "css_variables",
        vars_ok,
        "custom properties: " + ", ".join(sorted(variables))
        if vars_ok
        else ("missing: " + ", ".join(missing_vars + invalid_vars)),
    )

    contrast: List[Dict[str, Any]] = []
    for pair, foreground, background in _contrast_pairs(variables):
        ratio = contrast_ratio(foreground, background)
        entry_ok = ratio is not None and ratio >= 4.5 - 1e-9
        contrast.append(
            {
                "pair": pair,
                "foreground": foreground,
                "background": background,
                "ratio": round(ratio, 2) if ratio is not None else 0.0,
                "required": 4.5,
                "ok": bool(entry_ok),
            }
        )
    failed_pairs = [entry["pair"] for entry in contrast if not entry["ok"]]
    contrast_ok = bool(contrast) and not failed_pairs
    add(
        "contrast",
        contrast_ok,
        f"{len(contrast)} colour pair(s) meet WCAG AA 4.5:1 (normal text)"
        if contrast_ok
        else (
            "low contrast: " + ", ".join(failed_pairs)
            if failed_pairs
            else "no colour pairs could be checked"
        ),
    )

    overall = all(check["ok"] for check in checks)
    return {
        "ok": overall,
        "checks": checks,
        "contrast": contrast,
        "note": ACCESSIBILITY_NOTE,
    }

