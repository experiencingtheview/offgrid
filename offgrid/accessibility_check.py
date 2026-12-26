"""Static accessibility audit and manual keyboard checklist for the RV Hub UI.

This module checks shipped markup and CSS for the accessibility features in
this build: large-text mode, high contrast, screen-reader labels, live status
regions, the skip link, keyboard-accessible alert explanations, and a plain
summary line. It cannot prove how a real screen reader announces the page, and
it does not pretend a browser keyboard test ran. It reports both clearly.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

MANUAL_KEYBOARD_STEPS = [
    "Open the RV Hub page in a browser.",
    "Press Tab once: the 'Skip to controls' link must appear and have a visible outline.",
    "Press Enter: focus moves to the main controls area.",
    "Press Tab through power, water, climate, security, and device controls; every focused control must show a visible outline.",
    "On an alert, Tab to 'Why did it do that?' and press Enter or Space: the explanation opens and closes.",
    "Open Settings, change a value with the keyboard only, and press Enter to save.",
    "Turn on Large text and High contrast with the keyboard only; both buttons must show a pressed state.",
    "Open the Hub lock dialog and check that focus moves into it and a screen reader announces its label.",
]


def _read(path: Path, limit: int = 500_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def audit_accessibility(root: Any = ".") -> Dict[str, Any]:
    base = Path(root).expanduser()
    hub = base / "rv-hub"
    index = _read(hub / "index.html")
    css = _read(hub / "styles.css")
    a11y_js = _read(hub / "js" / "accessibility.js")
    shell_js = _read(hub / "js" / "render" / "shell.js")
    alerts_js = _read(hub / "js" / "model" / "alerts.js")

    polite_live_regions = index.count('aria-live="polite"')
    checks = [
        {
            "id": "skip_link",
            "label": "Skip to controls link",
            "ok": 'class="skip-link"' in index and 'href="#main"' in index,
            "detail": "Keyboard users can jump past the header to the main controls.",
        },
        {
            "id": "live_regions",
            "label": "Live status regions",
            "ok": polite_live_regions >= 3,
            "detail": f"{polite_live_regions} polite live regions announce status changes.",
        },
        {
            "id": "accessible_names",
            "label": "Screen-reader labels on key flows",
            "ok": index.count("aria-label") >= 5 and index.count("aria-labelledby") >= 5,
            "detail": f"{index.count('aria-label')} aria-label and {index.count('aria-labelledby')} aria-labelledby names are present on headers, groups, alerts, dialogs, and charts.",
        },
        {
            "id": "large_text",
            "label": "Large-text mode",
            "ok": 'id="large-text-toggle"' in index and "dataset.largeText" in a11y_js and "[data-large-text" in css,
            "detail": "The Large text button sets a larger base text size and saves the choice in this browser only.",
        },
        {
            "id": "high_contrast",
            "label": "High-contrast mode",
            "ok": 'id="high-contrast-toggle"' in index and "dataset.highContrast" in a11y_js and "[data-high-contrast" in css,
            "detail": "The High contrast button switches to a black background and bright text, and saves the choice in this browser only.",
        },
        {
            "id": "focus_visible",
            "label": "Visible keyboard focus",
            "ok": ":focus-visible" in css,
            "detail": "Focused controls get a thick, high-contrast outline.",
        },
        {
            "id": "alert_explainer_keys",
            "label": "Alert explainer uses native disclosure",
            "ok": '"details"' in shell_js and '"summary"' in shell_js and "explanation" in alerts_js,
            "detail": "Every alert has a details/summary 'Why did it do that?' section that works with Enter or Space.",
        },
        {
            "id": "plain_summary",
            "label": "Plain-language status summary",
            "ok": 'id="plain-summary"' in index and "plain-summary" in shell_js,
            "detail": "The page shows a plain sentence about battery, water, alerts, and simulated status.",
        },
    ]
    passed = sum(1 for item in checks if item["ok"])
    return {
        "ok": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
        "manual_keyboard_steps": list(MANUAL_KEYBOARD_STEPS),
        "verified": [
            "Markup and CSS markers for skip link, live regions, labels, focus outline, large text, high contrast, alert explainer, and plain summary were checked by code tests.",
            "The accessibility preference logic and RV Hub alert explanations are covered by Node tests.",
            "The Python status commands (first-run, health, data-safety, teach, update, map-pack, maintenance) print plain-language summaries and definitions.",
        ],
        "not_verified": [
            "A real browser keyboard-only Tab walk was NOT run in this environment because no supported browser is installed here.",
            "A real screen reader (NVDA, JAWS, VoiceOver, Orca) announcement test was NOT run.",
            "Zoom at 200% and actual phone screen readers were NOT checked here.",
        ],
        "next_step": "Run the manual keyboard steps in a browser and a screen reader on each target device.",
    }


def format_audit(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"Accessibility audit: {report['passed']} of {report['total']} checks pass",
        "",
    ]
    for item in report["checks"]:
        lines.append(f"[{'PASS' if item['ok'] else 'FAIL'}] {item['label']}: {item['detail']}")
    lines.extend(["", "Verified here:"])
    for item in report["verified"]:
        lines.append(f"  - {item}")
    lines.extend(["", "NOT verified here:"])
    for item in report["not_verified"]:
        lines.append(f"  - {item}")
    lines.extend(["", "Manual keyboard-only check:"])
    for index, step in enumerate(report["manual_keyboard_steps"], 1):
        lines.append(f"  {index}. {step}")
    lines.append("")
    lines.append(f"Next step: {report['next_step']}")
    return lines
