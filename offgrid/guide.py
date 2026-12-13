"""Turn a saved build tutorial into a review checklist.

This module is deliberately offline and deterministic.  It does not download a
video, call a model, or trust the transcript.  It pulls out likely steps,
parts, tools and safety notes, then writes a draft checklist for a human to
check against the official manual and the real hardware.

A video is not a manual.  A draft guide is never a safety certification.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .private import ensure_private_dir, harden_file, write_private_text

MAX_INPUT_CHARS = 400_000
MAX_GUIDE_BYTES = 2_000_000
MAX_STEPS = 40
MAX_PARTS = 40
MAX_TOOLS = 20
MAX_ITEM_CHARS = 320
MAX_PROGRESS_BYTES = 64_000
MAX_PROGRESS_ITEMS = 5_000
PROGRESS_SUFFIX = ".progress.json"
PROGRESS_GROUPS = ("checks", "warnings", "parts", "tools", "steps")
FINGERPRINT_GROUPS = ("start_checks", "warnings", "parts", "tools", "steps")

SAFETY_CHECKS = {
    "electrical": (
        "Turn off shore power, the inverter and the battery disconnect before "
        "electrical work."
    ),
    "battery": (
        "Wear eye protection and remove metal jewelry before battery work."
    ),
    "propane": (
        "Shut the propane valve before work. Use a leak detector, never a flame."
    ),
    "generator": (
        "Let the generator cool, then disconnect the start battery before service."
    ),
    "solar": (
        "Cover the panels or work in low light; a solar panel can make voltage "
        "in light."
    ),
    "roof": (
        "Use a stable ladder and a spotter. Do not work on the roof in wind or rain."
    ),
    "water": (
        "Close the water pump and the nearby valves before plumbing work."
    ),
}

BASE_START_CHECKS = (
    "Read the official manual for each part.",
    "Keep a fire extinguisher and a first-aid kit nearby.",
    "Stop if you smell gas, see damage or feel unsure. Ask a qualified person.",
)

SAFETY_LABELS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "electrical",
        re.compile(
            r"\b(?:electrical|electric|wiring|wire|breaker|fuse|120\s?v|"
            r"12\s?v|ac power|shore power|inverter|outlet)\b",
            re.IGNORECASE,
        ),
    ),
    ("battery", re.compile(r"\b(?:batter(?:y|ies)|lithium|lifepo4)\b", re.IGNORECASE)),
    ("propane", re.compile(r"\b(?:propane|gasoline|gas line|lpg|fuel)\b", re.IGNORECASE)),
    ("generator", re.compile(r"\b(?:generator|onan)\b", re.IGNORECASE)),
    ("solar", re.compile(r"\b(?:solar|photovoltaic|pv panel)\b", re.IGNORECASE)),
    ("roof", re.compile(r"\b(?:roof|ladder|awning)\b", re.IGNORECASE)),
    (
        "water",
        re.compile(
            r"\b(?:water|plumb(?:ing)?|water leak|leak|water valve|water tank|"
            r"water pump)\b",
            re.IGNORECASE,
        ),
    ),
)

UNSAFE_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (
        re.compile(r"\bback[- ]?feed(?:ing)?\b", re.IGNORECASE),
        "Backfeeding a panel can electrify lines that a utility worker expects "
        "to be dead.",
    ),
    (
        re.compile(
            r"\bwithout (?:a |the )?(?:proper )?transfer switch\b", re.IGNORECASE
        ),
        "Connecting a generator or inverter to a panel without a transfer "
        "switch can backfeed the grid.",
    ),
    (
        re.compile(
            r"\b(?:wire|wiring|connect|connecting|run|running|install|installing|"
            r"use|using|put|putting)\b.{0,40}"
            r"\b(?:without|no)\s+(?:a\s+|the\s+)?(?:fuse|breaker|gfci)\b",
            re.IGNORECASE,
        ),
        "A circuit without a fuse, breaker or GFCI has no overload protection.",
    ),
    (
        re.compile(
            r"\b(?:use|using|make|making|build|building|wire|wiring|connect|plug)\w*\b"
            r".{0,30}\bsuicide cord\b"
            r"|\bmale[- ]to[- ]male\s+(?:cord|adapter|plug|cable)\b",
            re.IGNORECASE,
        ),
        "A suicide cord or male-to-male cord can energize exposed prongs and "
        "backfeed the panel.",
    ),
    (
        re.compile(
            r"\b(?:plug|connect|hook|wire|feed|backfeed)\w*\b.{0,30}"
            r"\bgenerator\b.{0,30}\b(?:dryer|range)\s+(?:outlet|receptacle)\b"
            r"|\b(?:plug|connect|hook|wire|feed|backfeed)\w*\b.{0,30}"
            r"\b(?:dryer|range)\s+(?:outlet|receptacle)\b.{0,30}\bgenerator\b",
            re.IGNORECASE,
        ),
        "Backfeeding through a dryer or range outlet can electrify the panel "
        "and the grid.",
    ),
    (
        re.compile(
            r"\b(?:bypass(?:ing|ed)?|by-pass(?:ing|ed)?|jump(?:er|ing|ed)?|"
            r"disabl(?:e|ing|ed)|defeat(?:ing|ed)?)\b.{0,50}"
            r"\b(?:fuse|breaker|gfci|interlock|safety|ground|relay|bms|"
            r"battery management|alarm|lvd|low[- ]voltage disconnect)\b",
            re.IGNORECASE,
        ),
        "Bypassing a fuse, breaker, GFCI, interlock, BMS, alarm, low-voltage "
        "disconnect or ground removes a safety barrier.",
    ),
    (
        re.compile(
            r"\b(?:undersized|too small|thinner|smaller)\b.{0,30}\bwire\b",
            re.IGNORECASE,
        ),
        "Undersized wire can overheat and start a fire.",
    ),
    (
        re.compile(
            r"\b(?:run|running|use|using|put|place|operate|operating)\b.{0,40}"
            r"\bgenerator\b.{0,40}\b(?:inside|indoors|garage|enclosed|basement|"
            r"bedroom|rv|camper|trailer|motorhome|coach)\b",
            re.IGNORECASE,
        ),
        "Never run a generator indoors or in an enclosed space; carbon monoxide "
        "can kill.",
    ),
    (
        re.compile(
            r"\b(?:connect|wire|hook|install|put|insert)\w*\b.{0,40}"
            r"\bbatter(?:y|ies)\b.{0,30}\b(?:backwards?|reverse(?:d)?(?: polarity)?)\b",
            re.IGNORECASE,
        ),
        "Reversed battery polarity can destroy equipment and cause a fire.",
    ),
    (
        re.compile(
            r"\b(?:put|place|use|insert|screw|jam)\w*\b.{0,30}\bpenny\b.{0,30}"
            r"\b(?:fuse|fuse box|breaker)\b",
            re.IGNORECASE,
        ),
        "A penny or other metal object in a fuse box can bypass the fuse and "
        "start a fire.",
    ),
    (
        re.compile(
            r"\b(?:check|test|look)\w*\b.{0,40}\b(?:leak|propane|gas)\b.{0,40}"
            r"\b(?:flame|match|lighter)\b",
            re.IGNORECASE,
        ),
        "Never use a flame to look for a propane or gas leak.",
    ),
    (
        re.compile(
            r"\b(?:cut(?:ting)?|remov(?:e|ing|ed)|disconnect(?:ing|ed)?)\b"
            r".{0,30}\bground(?:ing)?\b",
            re.IGNORECASE,
        ),
        "Do not remove or cut a ground connection; it is a safety path.",
    ),
    (
        re.compile(
            r"\b(?:bigger|larger|oversized|oversize|higher[- ]rated|"
            r"higher\s+(?:rating|amperage|amp)|increas(?:e|ed|ing)|"
            r"upgrade(?:d|ing)?)\b.{0,30}\b(?:breaker|fuse)\b"
            r"|\b(?:breaker|fuse)\b.{0,30}\b(?:higher[- ]rated|"
            r"higher\s+(?:rating|amperage|amp))\b",
            re.IGNORECASE,
        ),
        "A larger or higher-rated breaker or fuse can let wire overheat "
        "before it trips.",
    ),
)
_HOUSE_PANEL_RE = re.compile(
    r"\b(?:connect|wire|hook|feed|backfeed|plug)\w*\b.{0,50}"
    r"\bgenerator\b.{0,50}\b(?:house|home|main|breaker)\s+panel\b"
    r"|\b(?:connect|wire|hook|feed|backfeed|plug)\w*\b.{0,50}"
    r"\b(?:house|home|main|breaker)\s+panel\b.{0,50}\bgenerator\b",
    re.IGNORECASE,
)
_HAZARD_STATEMENT = re.compile(
    r"^(?:backfeeding|bypassing|cutting|removing|disconnecting|connecting|"
    r"using|running|overloading|overcharging)\b.{0,140}"
    r"\b(?:is|are|can be)\s+(?:dangerous|unsafe|deadly|fatal|a fire hazard)\b"
    r"|^(?:backfeeding|bypassing|cutting|removing|disconnecting|connecting|"
    r"using|running|overloading|overcharging)\b.{0,140}"
    r"\bcan\s+(?:kill|electrocute|start a fire|burn)\b",
    re.IGNORECASE,
)
_SAFETY_TERMS = re.compile(
    r"\b(?:propane|gas|generator|batter(?:y|ies)|lithium|solar|inverter|"
    r"shore power|120\s?v|12\s?v|electrical|wiring|wire|breaker|fuse|ground|"
    r"roof|ladder|carbon monoxide|smoke|fire|fuel|water leak|pressure|drill|"
    r"cut)\b",
    re.IGNORECASE,
)
_WARNING_START = re.compile(
    r"^(?:warning|caution|danger|important|never|do not|don't|avoid|"
    r"be careful|make sure|always|only)\b",
    re.IGNORECASE,
)
_WARNING_CUE = re.compile(
    r"\b(?:you\s+(?:should|must|need to)\s+(?:never|not)|"
    r"make sure\s+(?:you\s+)?(?:never|not)|never|do not|don't|avoid|"
    r"be careful)\b",
    re.IGNORECASE,
)
_CLAUSE_BREAK = re.compile(
    r"[.;!?]|,\s+|\b(?:but|then)\b",
    re.IGNORECASE,
)
_NEGATION_CUE = re.compile(
    r"\b(?:do not|don't|never|avoid|must not|should not|cannot|can't)\b",
    re.IGNORECASE,
)
_SAFETY_ACTION = re.compile(
    r"\b(?:must|always|never|only|stop|ask|wear|avoid|do not|keep away|"
    r"make sure)\b",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?P<name>parts?|materials?|supplies|tools?|equipment|"
    r"warnings?|safety|caution|steps?|instructions?|procedure)\s*:?\s*$",
    re.IGNORECASE,
)
_LIST_RE = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+(?P<text>.+?)\s*$")
_NUMBERED_RE = re.compile(r"^\s*\d{1,2}[.)]\s+")
_STEP_LABEL_RE = re.compile(
    r"^\s*step\s+\d{1,2}\s*[:.)-]?\s+(?P<text>.+?)\s*$", re.IGNORECASE
)
_INLINE_SECTION_RE = re.compile(
    r"^\s*(?P<name>parts?|materials?|supplies|tools?|equipment)\s*[:\-]\s*"
    r"(?P<items>.+?)\s*$",
    re.IGNORECASE,
)
_NEED_RE = re.compile(
    r"^(?:you(?:'ll| will)? need|you need|we(?:'ll| will)? need|we need|"
    r"i(?:'ll| will)? need|i need)\s+(?P<items>.+)$",
    re.IGNORECASE,
)
_FILLER_RE = re.compile(
    r"^(?:hey|hi|hello|welcome back|welcome to|thanks for watching|"
    r"today we|today i|in this video|in this tutorial|in today's video|"
    r"let me|let's|i'm|i am|we're|we are|"
    r"you can see|take a look|have a look|look at|watch this|check it out|"
    r"this video is sponsored|sponsored by|use code|use promo|"
    r"link in the description|check the description)\b",
    re.IGNORECASE,
)
_FIRST_PERSON_RE = re.compile(
    r"^(?:i|we)\s+(?:used|use|took|take|have|had|am|are|was|were|"
    r"went|go|show|showed|found|like|love)\b",
    re.IGNORECASE,
)
_TIMESTAMP_RE = re.compile(
    r"^\s*(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?|\(\d{1,2}:\d{2}(?::\d{2})?\))"
    r"\s*[-–—:]?\s*"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOOLS_HINT = re.compile(
    r"\b(?:tools?|screwdriver|wrench|drill|multimeter|crimper|saw|pliers|"
    r"socket|tape measure|clamp meter)\b",
    re.IGNORECASE,
)
_LEADING_FILLER = re.compile(
    r"^(?:first|then|next|after that|finally|now|so|okay|ok|alright)"
    r"[,;:\s]+",
    re.IGNORECASE,
)
_SAFE_SLUG = re.compile(r"[^a-z0-9]+")
_GUIDE_SOURCE_RE = re.compile(r"^Source:\s*(?P<text>.*?)\s*$")
_GUIDE_CHECK_RE = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s+(?P<text>.+?)\s*$")
_GUIDE_STEP_RE = re.compile(r"^\s*\d{1,3}[.)]\s+\[[ xX]\]\s+(?P<text>.+?)\s*$")
_GUIDE_UNSAFE_RE = re.compile(r"^\s*-\s+\*\*(?P<text>.+?)\*\*\s*$")
_GUIDE_REASON_RE = re.compile(r"^\s{2,}-\s+Why:\s+(?P<text>.+?)\s*$")
_GUIDE_PART_PLACEHOLDER = (
    "None found. Add the parts list from the video or the manual."
)
_GUIDE_TOOL_PLACEHOLDER = (
    "None found. Add the tools you will use before you start."
)

STEP_VERBS = {
    "add",
    "adjust",
    "apply",
    "attach",
    "avoid",
    "bolt",
    "check",
    "clamp",
    "clean",
    "close",
    "connect",
    "cover",
    "crimp",
    "cut",
    "disconnect",
    "drain",
    "drill",
    "fill",
    "flip",
    "inspect",
    "install",
    "insert",
    "keep",
    "label",
    "let",
    "lift",
    "loosen",
    "make",
    "measure",
    "mount",
    "move",
    "open",
    "place",
    "plug",
    "press",
    "pull",
    "push",
    "put",
    "read",
    "release",
    "remove",
    "replace",
    "route",
    "run",
    "screw",
    "seal",
    "secure",
    "set",
    "shut",
    "slide",
    "solder",
    "start",
    "stop",
    "strip",
    "support",
    "switch",
    "take",
    "test",
    "tighten",
    "turn",
    "unplug",
    "use",
    "verify",
    "wait",
    "wear",
    "wire",
}


class GuideError(Exception):
    """Raised when a transcript cannot become a useful draft."""


@dataclass(frozen=True)
class Guide:
    title: str
    source: str
    steps: Tuple[str, ...] = field(default_factory=tuple)
    parts: Tuple[str, ...] = field(default_factory=tuple)
    tools: Tuple[str, ...] = field(default_factory=tuple)
    warnings: Tuple[str, ...] = field(default_factory=tuple)
    unsafe: Tuple[Tuple[str, Tuple[str, ...]], ...] = field(default_factory=tuple)
    safety: Tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "source": self.source,
            "steps": list(self.steps),
            "parts": list(self.parts),
            "tools": list(self.tools),
            "warnings": list(self.warnings),
            "unsafe": [
                {"text": text, "reasons": list(reasons)}
                for text, reasons in self.unsafe
            ],
            "safety": list(self.safety),
            "start_checks": list(self.start_checks()),
        }

    def start_checks(self) -> Tuple[str, ...]:
        checks = [SAFETY_CHECKS[label] for label in self.safety if label in SAFETY_CHECKS]
        checks.extend(BASE_START_CHECKS)
        return tuple(checks)

    def markdown(self) -> str:
        lines: List[str] = [
            f"# Build guide: {self.title}",
            "",
            f"Source: {self.source or 'pasted text'}",
            "Status: draft — not a safety certification.",
            "",
            "> Check every step against the official manual. Ask a qualified person",
            "> before you work on propane, AC power, batteries, the generator or the",
            "> roof. A video is not a manual.",
            "",
        ]
        lines.extend(["## Safety checks", ""])
        lines.extend(f"- [ ] {check}" for check in self.start_checks())
        lines.append("")
        if self.warnings:
            lines.extend(["## Warnings found", ""])
            lines.extend(f"- [ ] {warning}" for warning in self.warnings)
            lines.append("")
        if self.unsafe:
            lines.extend(
                [
                    "## Unsafe instructions found",
                    "",
                    "Do not follow these. They were removed from the checklist.",
                    "",
                ]
            )
            for text, reasons in self.unsafe:
                lines.append(f"- **{text}**")
                lines.extend(f"  - Why: {reason}" for reason in reasons)
            lines.append("")
        lines.extend(["## Parts and materials", ""])
        if self.parts:
            lines.extend(f"- [ ] {part}" for part in self.parts)
        else:
            lines.append(
                "- [ ] None found. Add the parts list from the video or the manual."
            )
        lines.extend(["", "## Tools", ""])
        if self.tools:
            lines.extend(f"- [ ] {tool}" for tool in self.tools)
        else:
            lines.append(
                "- [ ] None found. Add the tools you will use before you start."
            )
        lines.extend(["", "## Steps", ""])
        lines.append(
            "Every step below is unverified. Check it against the manual before "
            "you do it."
        )
        lines.append("")
        if self.steps:
            lines.extend(
                f"{index}. [ ] {step}" for index, step in enumerate(self.steps, 1)
            )
        else:
            lines.append(
                "No clear steps found. Read the transcript again or add your own notes."
            )
        lines.extend(
            [
                "",
                "Keep this list next to the work. Mark a step only after you check it.",
            ]
        )
        return "\n".join(lines)


def _clean(text: str) -> str:
    value = _TIMESTAMP_RE.sub("", str(text or ""))
    value = re.sub(r"\s+", " ", value).strip(" -–—:;\"“”")
    if len(value) > MAX_ITEM_CHARS:
        value = value[: MAX_ITEM_CHARS - 1].rstrip() + "…"
    return value


def _dedupe(items: Iterable[str], limit: int = 0) -> Tuple[str, ...]:
    seen = set()
    out: List[str] = []
    for item in items:
        key = re.sub(r"[^a-z0-9]+", " ", item.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
        if limit and len(out) >= limit:
            break
    return tuple(out)


def _looks_like_step(text: str) -> bool:
    value = _LEADING_FILLER.sub("", text)
    match = re.match(r"[A-Za-z']+", value)
    return bool(match and match.group(0).lower() in STEP_VERBS)


def _looks_like_warning(text: str) -> bool:
    if (
        _WARNING_START.search(text)
        or _WARNING_CUE.search(text)
        or _HAZARD_STATEMENT.search(text)
    ):
        return True
    return bool(_SAFETY_TERMS.search(text) and _SAFETY_ACTION.search(text))


def _is_noise(text: str) -> bool:
    return bool(_FILLER_RE.match(text) or _FIRST_PERSON_RE.match(text))


def _split_items(value: str) -> List[str]:
    return [
        piece.strip(" .")
        for piece in re.split(r"\s*(?:,|;|\band\b)\s*", value)
        if piece.strip(" .")
    ]


def _negated_before(text: str, index: int) -> bool:
    clause = _CLAUSE_BREAK.split(text[:index])[-1]
    return bool(_NEGATION_CUE.search(clause))


def _unsafe_reasons(text: str) -> Tuple[str, ...]:
    if _HAZARD_STATEMENT.search(text):
        return ()
    reasons: List[str] = []
    for pattern, reason in UNSAFE_PATTERNS:
        match = pattern.search(text)
        if match and not _negated_before(text, match.start()):
            if reason not in reasons:
                reasons.append(reason)
    panel = _HOUSE_PANEL_RE.search(text)
    if (
        panel
        and not _negated_before(text, panel.start())
        and not re.search(r"\btransfer switch\b", text, re.IGNORECASE)
    ):
        reason = (
            "Connecting a generator to a house panel without a transfer switch "
            "can backfeed the grid."
        )
        if reason not in reasons:
            reasons.append(reason)
    return tuple(reasons)


def _safety_labels(text: str) -> Tuple[str, ...]:
    return tuple(name for name, pattern in SAFETY_LABELS if pattern.search(text))


def _section_for(name: str) -> str:
    value = name.lower()
    if value.startswith(("part", "material", "suppl")):
        return "parts"
    if value.startswith(("tool", "equipment")):
        return "tools"
    if value.startswith(("warn", "safety", "caution")):
        return "warnings"
    if value.startswith(("step", "instruction", "procedure")):
        return "steps"
    return ""


def extract_guide(
    text: str,
    *,
    title: str = "",
    source: str = "",
) -> Guide:
    """Extract a review-only checklist from a saved transcript.

    Raises ``GuideError`` when the text is empty, too long or has nothing
    usable to save.  Unsafe instructions are kept out of the checklist.
    """

    raw = str(text or "")
    if len(raw) > MAX_INPUT_CHARS:
        raise GuideError(
            f"transcript is too long; keep it under {MAX_INPUT_CHARS:,} characters"
        )
    steps: List[str] = []
    parts: List[str] = []
    tools: List[str] = []
    warnings: List[str] = []
    unsafe: List[Tuple[str, Tuple[str, ...]]] = []
    section = ""
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        heading = _HEADING_RE.match(stripped)
        if heading:
            section = _section_for(heading.group("name"))
            continue
        inline = _INLINE_SECTION_RE.match(stripped)
        if inline:
            target = _section_for(inline.group("name"))
            for piece in _split_items(inline.group("items")):
                cleaned = _clean(piece)
                if len(cleaned) < 2 or _is_noise(cleaned):
                    continue
                reasons = _unsafe_reasons(cleaned)
                if reasons:
                    unsafe.append((cleaned, reasons))
                    continue
                if target == "warnings":
                    warnings.append(cleaned)
                elif target == "parts":
                    parts.append(cleaned)
                elif target == "tools":
                    tools.append(cleaned)
                elif _looks_like_step(cleaned):
                    steps.append(cleaned)
            continue
        step_label = _STEP_LABEL_RE.match(stripped)
        if step_label:
            section = "steps"
        item = _LIST_RE.match(stripped)
        numbered = bool(_NUMBERED_RE.match(stripped)) or bool(step_label)
        if step_label:
            candidates = [step_label.group("text")]
        elif item:
            candidates = [item.group("text")]
        else:
            candidates = [
                piece for piece in _SENTENCE_SPLIT.split(stripped) if piece.strip()
            ]
        for candidate in candidates:
            cleaned = _clean(candidate)
            if len(cleaned) < 3 or _is_noise(cleaned):
                continue
            reasons = _unsafe_reasons(cleaned)
            if reasons:
                unsafe.append((cleaned, reasons))
                continue
            if _looks_like_warning(cleaned):
                warnings.append(cleaned)
                continue
            if section == "warnings":
                warnings.append(cleaned)
                continue
            if section == "parts":
                parts.append(cleaned)
                continue
            if section == "tools":
                tools.append(cleaned)
                continue
            need = _NEED_RE.match(cleaned)
            if need and not re.match(r"^to\b", need.group("items"), re.IGNORECASE):
                items = _split_items(need.group("items"))
                target = (
                    "tools"
                    if any(_TOOLS_HINT.search(piece) for piece in items)
                    else "parts"
                )
                for piece in items:
                    prepared = _clean(piece)
                    if len(prepared) >= 2:
                        (tools if target == "tools" else parts).append(prepared)
                continue
            if section == "steps":
                if numbered or _looks_like_step(cleaned):
                    steps.append(cleaned)
                continue
            if numbered or _looks_like_step(cleaned):
                steps.append(cleaned)
                continue
            if _TOOLS_HINT.search(cleaned):
                tools.append(cleaned)

    if not (steps or parts or tools or warnings or unsafe):
        raise GuideError("no usable steps, parts, tools or warnings were found")

    return Guide(
        title=(title or "Build guide").strip(),
        source=(source or "pasted text").strip(),
        steps=_dedupe(steps, MAX_STEPS),
        parts=_dedupe(parts, MAX_PARTS),
        tools=_dedupe(tools, MAX_TOOLS),
        warnings=_dedupe(warnings),
        unsafe=tuple(unsafe),
        safety=_safety_labels(raw),
    )


def slugify(value: str) -> str:
    slug = _SAFE_SLUG.sub("-", (value or "").lower()).strip("-")
    return slug[:60] or "build-guide"


def default_path(root: Path, title: str) -> Path:
    return Path(root) / ".offgrid" / "guides" / (slugify(title) + ".md")


def guide_title(markdown: str, fallback: str = "") -> str:
    """Read the title from the first line of a saved guide."""

    first = markdown.splitlines()[:1]
    title = first[0].removeprefix("# Build guide: ").strip() if first else ""
    return title or fallback


def checklist_from_markdown(
    markdown: str, fallback_title: str = ""
) -> Dict[str, Any]:
    """Rebuild the interactive checklist from a saved guide's Markdown.

    The Markdown is the portable record.  Parsing it lets a second device show
    checkboxes without a local browser cache.  The parser accepts the format
    written by :meth:`Guide.markdown` and ignores prose and unknown sections.
    """

    sections = {
        "safety checks": "checks",
        "warnings found": "warnings",
        "unsafe instructions found": "unsafe",
        "parts and materials": "parts",
        "tools": "tools",
        "steps": "steps",
    }
    groups: Dict[str, List[str]] = {
        "checks": [],
        "warnings": [],
        "parts": [],
        "tools": [],
        "steps": [],
    }
    unsafe: List[Tuple[str, List[str]]] = []
    title = str(fallback_title or "")
    source = ""
    section = ""
    for line in (
        str(markdown or "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .splitlines()
    ):
        if line.startswith("# Build guide: "):
            value = line.removeprefix("# Build guide: ").strip()
            if value:
                title = value
            continue
        source_match = _GUIDE_SOURCE_RE.match(line)
        if source_match and not source:
            source = source_match.group("text").strip()
            continue
        if line.startswith("## "):
            section = sections.get(line[3:].strip().lower(), "")
            continue
        if section == "unsafe":
            unsafe_match = _GUIDE_UNSAFE_RE.match(line)
            if unsafe_match:
                unsafe.append((unsafe_match.group("text").strip(), []))
                continue
            reason_match = _GUIDE_REASON_RE.match(line)
            if reason_match and unsafe:
                unsafe[-1][1].append(reason_match.group("text").strip())
            continue
        if section not in groups:
            continue
        item = _GUIDE_CHECK_RE.match(line)
        if section == "steps" and not item:
            item = _GUIDE_STEP_RE.match(line)
        if not item:
            continue
        value = item.group("text").strip()
        if not value:
            continue
        if section == "parts" and value == _GUIDE_PART_PLACEHOLDER:
            continue
        if section == "tools" and value == _GUIDE_TOOL_PLACEHOLDER:
            continue
        groups[section].append(value)
    return {
        "title": title,
        "source": source,
        "start_checks": groups["checks"],
        "warnings": groups["warnings"],
        "parts": groups["parts"],
        "tools": groups["tools"],
        "steps": groups["steps"],
        "unsafe": [
            {"text": text, "reasons": reasons} for text, reasons in unsafe
        ],
    }


def guide_fingerprint(checklist: Dict[str, Any]) -> str:
    """Hash the checklist items that can carry marks.

    The fingerprint ignores the file name, line endings, a UTF-8 BOM and prose
    around the checklist, so marks follow a guide copied to another device.
    """

    payload = {
        group: list(checklist.get(group) or []) for group in FINGERPRINT_GROUPS
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def progress_path(guide_path: Path) -> Path:
    """Return the private progress file beside a Markdown guide."""

    return Path(guide_path).with_suffix(PROGRESS_SUFFIX)


def guide_generation(guide_path: Path) -> str:
    """Return a token that changes when the guide file is replaced.

    The token is not stored in the progress file.  It only proves that a save
    belongs to the guide the browser opened, so a force rebuild can reject a
    save that was already in flight.
    """

    stat = Path(guide_path).stat()
    return ":".join(
        str(value)
        for value in (
            getattr(stat, "st_dev", 0),
            getattr(stat, "st_ino", 0),
            getattr(stat, "st_mtime_ns", 0),
            getattr(stat, "st_ctime_ns", 0),
            stat.st_size,
        )
    )


def _empty_marks() -> Dict[str, List[int]]:
    return {group: [] for group in PROGRESS_GROUPS}


def _mark_lengths(checklist: Dict[str, Any]) -> Dict[str, int]:
    return {
        "checks": len(checklist.get("start_checks") or []),
        "warnings": len(checklist.get("warnings") or []),
        "parts": len(checklist.get("parts") or []),
        "tools": len(checklist.get("tools") or []),
        "steps": len(checklist.get("steps") or []),
    }


def normalize_guide_marks(
    marks: Any, checklist: Dict[str, Any], *, strict: bool = True
) -> Dict[str, List[int]]:
    """Keep only whole, in-range item indexes for each checklist group.

    A saved file is untrusted.  Reads ignore bad entries; writes reject them so
    a client cannot silently save a mark for an item that does not exist.
    """

    lengths = _mark_lengths(checklist)
    if marks is None:
        if strict:
            raise GuideError("marks must be an object")
        return _empty_marks()
    if not isinstance(marks, dict):
        if strict:
            raise GuideError("marks must be an object")
        return _empty_marks()
    result = _empty_marks()
    total = 0
    for group, values in marks.items():
        if group not in lengths:
            if strict:
                raise GuideError("marks contain an unknown checklist group")
            continue
        if not isinstance(values, list):
            if strict:
                raise GuideError(f"marks for {group} must be a list")
            continue
        seen = set()
        for value in values:
            if isinstance(value, bool) or not isinstance(value, int):
                if strict:
                    raise GuideError(f"marks for {group} must use whole numbers")
                continue
            if value < 0 or value >= lengths[group]:
                if strict:
                    raise GuideError(
                        f"mark {value} is outside the {group} checklist"
                    )
                continue
            if value in seen:
                continue
            seen.add(value)
            result[group].append(value)
            total += 1
            if total > MAX_PROGRESS_ITEMS:
                if strict:
                    raise GuideError("too many checklist marks")
                return _empty_marks()
    for group in result:
        result[group].sort()
    return result


def read_guide_progress(
    guide_path: Path, sha256: str, checklist: Dict[str, Any]
) -> Dict[str, Any]:
    """Read marks for the current checklist fingerprint.

    Missing, oversized, malformed, stale or symlinked sidecars are treated as
    no marks.  Progress is a convenience, never part of the safety decision.
    The stored file name is only a hint: a sidecar renamed with its guide still
    applies when the checklist fingerprint matches.  The supplied fingerprint
    must also match the supplied checklist.
    """

    empty = {"marks": _empty_marks(), "updated_at": "", "revision": 0}
    if guide_fingerprint(checklist) != str(sha256 or "").lower():
        return empty
    path = progress_path(guide_path)
    try:
        if path.is_symlink():
            return empty
        stat = path.stat()
        if not path.is_file() or stat.st_size > MAX_PROGRESS_BYTES:
            return empty
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError, RecursionError):
        return empty
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return empty
    if str(payload.get("sha256") or "").lower() != str(sha256 or "").lower():
        return empty
    updated_at = payload.get("updated_at")
    revision = payload.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        revision = 0
    return {
        "marks": normalize_guide_marks(
            payload.get("marks"), checklist, strict=False
        ),
        "updated_at": updated_at if isinstance(updated_at, str) else "",
        "revision": revision,
    }


def _progress_page_revision(path: Path) -> Tuple[str, int]:
    """Return the stored page session and that page's last accepted revision."""

    try:
        if path.is_symlink():
            return "", 0
        stat = path.stat()
        if not path.is_file() or stat.st_size > MAX_PROGRESS_BYTES:
            return "", 0
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError, RecursionError):
        return "", 0
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return "", 0
    session = payload.get("session")
    revision = payload.get("page_revision")
    if (
        isinstance(session, str)
        and isinstance(revision, int)
        and not isinstance(revision, bool)
        and revision >= 0
    ):
        return session, revision
    return "", 0


def _merge_guide_marks(
    current: Dict[str, Any], base: Dict[str, Any], incoming: Dict[str, Any]
) -> Dict[str, List[int]]:
    """Apply the changes from base to incoming onto the current marks."""

    merged: Dict[str, List[int]] = {}
    for group in PROGRESS_GROUPS:
        current_values = set(current.get(group) or [])
        base_values = set(base.get(group) or [])
        incoming_values = set(incoming.get(group) or [])
        values = (current_values - (base_values - incoming_values)) | (
            incoming_values - base_values
        )
        merged[group] = sorted(values)
    return merged


def write_guide_progress(
    guide_path: Path,
    sha256: str,
    marks: Any,
    checklist: Dict[str, Any],
    *,
    session: str = "",
    revision: int = 0,
    base_marks: Any = None,
    base_revision: int = 0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Write a small, atomic progress file beside the Markdown guide.

    A save may carry a page session and a revision.  When the session matches
    the stored file, an older revision is ignored, so a page-hide flush cannot
    be overwritten by an earlier request that finishes later.

    A save can also carry the marks and file revision it started from.  If
    another tab or device saved first, only this save's added and removed
    checks are applied to the latest marks.  That keeps both tabs' checks.
    """

    target = Path(guide_path)
    if target.suffix.lower() != ".md":
        raise GuideError("progress needs a Markdown guide")
    session = str(session or "")
    if len(session) > 128:
        raise GuideError("progress session is too long")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise GuideError("progress revision is not valid")
    digest = str(sha256 or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise GuideError("guide fingerprint is not valid")
    if digest != guide_fingerprint(checklist):
        raise GuideError("the guide changed; reopen it before saving marks")
    normalized = normalize_guide_marks(marks, checklist, strict=True)
    base = None
    if base_marks is not None:
        if (
            isinstance(base_revision, bool)
            or not isinstance(base_revision, int)
            or base_revision < 0
        ):
            raise GuideError("guide base revision is not valid")
        base = normalize_guide_marks(base_marks, checklist, strict=True)
    path = progress_path(target)
    if session:
        stored_session, stored_revision = _progress_page_revision(path)
        if stored_session == session and revision <= stored_revision:
            current = read_guide_progress(target, digest, checklist)
            return {
                "marks": current["marks"],
                "updated_at": current["updated_at"],
                "revision": current["revision"],
                "merged": False,
                "file": path.name,
            }
    current = read_guide_progress(target, digest, checklist)
    merged = base is not None and current["revision"] > base_revision
    next_marks = normalized
    if merged:
        next_marks = _merge_guide_marks(current["marks"], base, normalized)
    next_revision = current["revision"] + 1
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    updated_at = stamp.isoformat(timespec="seconds").replace("+00:00", "Z")
    payload = {
        "version": 1,
        "guide": target.name,
        "sha256": digest,
        "updated_at": updated_at,
        "session": session,
        "revision": next_revision,
        "page_revision": revision,
        "marks": next_marks,
    }
    text = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ) + "\n"
    if len(text.encode("utf-8")) > MAX_PROGRESS_BYTES:
        raise GuideError("checklist marks are too large")
    write_private_text(path, text)
    return {
        "marks": next_marks,
        "updated_at": updated_at,
        "revision": next_revision,
        "merged": merged,
        "file": path.name,
    }


def write_guide(guide: Guide, target: Path, *, force: bool = False) -> Path:
    """Write the draft checklist.  Never replace one without ``force``.

    A no-force write reserves the target with an exclusive create, so two
    callers cannot both pass an existence check and overwrite each other.
    """

    target = Path(target)
    ensure_private_dir(target.parent)
    if not force:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(str(target), flags, 0o600)
        except FileExistsError:
            raise GuideError(
                f"guide already exists: {target} (use --force to replace it)"
            ) from None
        os.close(descriptor)
        harden_file(target)
    try:
        write_private_text(target, guide.markdown().rstrip() + "\n")
    except BaseException:
        if not force:
            try:
                target.unlink()
            except OSError:
                pass
        raise
    try:
        progress_path(target).unlink(missing_ok=True)
    except OSError as exc:
        raise GuideError(
            f"guide was saved, but old marks could not be cleared: {exc}"
        ) from exc
    return target


def guides_directory(root: Path) -> Optional[Path]:
    """Return the private guides directory, or ``None`` if it escapes the root."""

    root = Path(root).resolve()
    try:
        directory = (root / ".offgrid" / "guides").resolve()
        directory.relative_to(root)
    except (OSError, ValueError):
        return None
    return directory


def list_guides(root: Path) -> List[Dict[str, Any]]:
    root = Path(root).resolve()
    directory = guides_directory(root)
    if directory is None or not directory.is_dir():
        return []
    found: List[Tuple[float, Dict[str, Any]]] = []
    for candidate in directory.glob("*.md"):
        try:
            path = candidate.resolve()
            if path.parent != directory or not path.is_file():
                continue
            stat = path.stat()
            if stat.st_size > MAX_GUIDE_BYTES:
                continue
            with path.open("rb") as handle:
                first = handle.readline(4096).decode("utf-8", errors="replace")
        except OSError:
            continue
        found.append(
            (
                stat.st_mtime,
                {
                    "path": path.relative_to(root).as_posix(),
                    "title": guide_title(first, path.stem),
                },
            )
        )
    found.sort(key=lambda item: item[0], reverse=True)
    return [row for _, row in found]


def clean_captions(text: str) -> str:
    """Turn SRT/VTT cue blocks into plain transcript lines."""

    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines: List[str] = []
    for block in blocks:
        cue: List[str] = []
        for line in block.splitlines():
            value = line.strip()
            if (
                not value
                or value == "WEBVTT"
                or value.startswith(("NOTE", "Kind:", "Language:"))
                or re.fullmatch(r"\d{1,4}", value)
                or "-->" in value
            ):
                continue
            value = html.unescape(re.sub(r"<[^>]+>", "", value)).strip()
            if value:
                cue.append(value)
        joined = " ".join(cue).strip()
        if joined and (not lines or lines[-1] != joined):
            lines.append(joined)
    return "\n".join(lines)


def read_transcript(path: Path) -> str:
    """Read a UTF-8 transcript, including SRT/VTT captions."""

    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GuideError(f"could not read transcript: {exc}") from exc
    if size > MAX_INPUT_CHARS * 4:
        raise GuideError("transcript is too large; split it into smaller parts")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise GuideError(f"could not read transcript: {exc}") from exc
    if "\x00" in text:
        raise GuideError("transcript looks like a binary file, not text")
    if path.suffix.lower() in {".srt", ".vtt"}:
        text = clean_captions(text)
    if len(text) > MAX_INPUT_CHARS:
        raise GuideError(
            f"transcript is too long; keep it under {MAX_INPUT_CHARS:,} characters"
        )
    return text
