"""Hardware fit checker: which kit tier this machine is, and which model fits.

This module reads the machine's CPU, memory, graphics, and free storage, then
maps them to the four OffGrid kit tiers described in docs/MODEL_KITS.md:

  * Broke Boy (phone or Pi)
  * Starter
  * Mid
  * High / small server room

It then lists which local models fit, with honest limits. Every number is
measured or entered by the user. Nothing here benchmarks speed or measures
power draw. Power figures are only arithmetic on the user's own entries and are
labelled as assumptions.

Meta Muse Glimmer 1.5 stays a High-tier candidate only, as docs/MODEL_KITS.md
requires. It is never recommended for a smaller tier and never downloaded by
OffGrid.

Standard library only, offline, read-only.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import hardware

TIER_ORDER: Tuple[str, ...] = ("broke_boy", "starter", "mid", "high")

TIER_LABELS: Dict[str, str] = {
    "broke_boy": "Broke Boy (phone or Pi)",
    "starter": "Starter",
    "mid": "Mid",
    "high": "High / small server room",
    "unknown": "Unknown (memory was not measured)",
}

TIER_SUMMARIES: Dict[str, str] = {
    "broke_boy": "A phone, a small board computer like a Raspberry Pi, or a very small computer. Small models only.",
    "starter": "A basic laptop or desktop that can run the smaller models.",
    "mid": "A mid-size laptop, desktop or small GPU machine that can run 7B to 14B models.",
    "high": "A large-memory desktop, a 24 GB GPU machine, or a small server room.",
    "unknown": "OffGrid could not measure memory, so it does not claim a tier.",
}

# Download sizes and memory needs come from the README model table. They are
# planning figures, not promises of speed.
MODELS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "0.5b",
        "name": "Qwen2.5-Coder 0.5B",
        "disk_gb": 0.4,
        "ram_gb": 2.0,
        "tiers": ("broke_boy", "starter", "mid", "high"),
        "note": "tiny first-run starter; fastest way to try OffGrid",
        "first_run": True,
    },
    {
        "id": "3b",
        "name": "Qwen2.5-Coder 3B",
        "disk_gb": 2.0,
        "ram_gb": 6.0,
        "tiers": ("broke_boy", "starter", "mid", "high"),
        "note": "fine for one-file changes and quick questions",
        "first_run": True,
    },
    {
        "id": "7b",
        "name": "Qwen2.5-Coder 7B",
        "disk_gb": 4.7,
        "ram_gb": 10.0,
        "tiers": ("starter", "mid", "high"),
        "note": "balanced default for a laptop or desktop",
    },
    {
        "id": "12b",
        "name": "Mellum2.1-12B-A2.5B-Thinking",
        "disk_gb": 8.1,
        "ram_gb": 16.0,
        "tiers": ("mid", "high"),
        "note": "strong laptop-class option for long coding runs",
    },
    {
        "id": "14b",
        "name": "Qwen2.5-Coder 14B",
        "disk_gb": 9.0,
        "ram_gb": 20.0,
        "tiers": ("mid", "high"),
        "note": "better review and multi-file reasoning",
    },
    {
        "id": "35b",
        "name": "Qwen3.6-35B-A3B",
        "disk_gb": 20.5,
        "ram_gb": 32.0,
        "tiers": ("high",),
        "note": "strong high-end option; slower on a CPU-only machine",
    },
    {
        "id": "80b",
        "name": "Qwen3-Next-80B-A3B",
        "disk_gb": 48.4,
        "ram_gb": 64.0,
        "tiers": ("high",),
        "note": "explicit opt-in only; needs a fast SSD and a high-RAM machine",
        "opt_in": True,
    },
    {
        "id": "glimmer",
        "name": "Meta Muse Glimmer 1.5 (High-tier candidate only)",
        "disk_gb": 19.0,
        "ram_gb": 32.0,
        "vram_gb": 24.0,
        "tiers": ("high",),
        "note": (
            "parked High-kit / small-server-room candidate: 30B, text and images, "
            "up to 1M tokens. Not bundled, not downloaded by OffGrid, and not "
            "promised for any kit until exact-hardware tests pass."
        ),
        "candidate_only": True,
    },
)

GLIMMER_ID = "glimmer"


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) and number >= 0 else default


def _disc(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def classify_tier(raw: Dict[str, Any]) -> Tuple[str, str]:
    """Return (tier_key, reason). Conservative and based only on measurements."""
    ram = _num(raw.get("ram_gb"))
    vram = _num(raw.get("vram_gb"))
    cores = int(_num(raw.get("cpu_count"), 1)) or 1
    accelerators = [str(item).lower() for item in (raw.get("accelerators") or [])]
    machine = str(raw.get("machine") or "").lower()
    android = bool(raw.get("android"))
    gpu = bool(accelerators)
    apple = any("apple" in item for item in accelerators)

    if ram <= 0 and vram <= 0:
        return (
            "unknown",
            "Memory was not measured. OffGrid does not guess a tier; run again "
            "on a machine that reports RAM, or enter it yourself.",
        )

    if vram >= 24 or ram >= 32:
        detail = (
            f"{_disc(vram)} GB of graphics memory"
            if vram >= 24
            else f"{_disc(ram)} GB of RAM"
        )
        if android and ram < 32:
            return (
                "broke_boy",
                "This is an Android phone or tablet. OffGrid keeps phone-class "
                "devices on small models.",
            )
        return (
            "high",
            f"Meets the High / small-server-room gate with {detail}"
            + (f" and {cores} CPU cores." if cores else "."),
        )

    if vram >= 8 or ram >= 16:
        return (
            "mid",
            f"{_disc(ram)} GB RAM and {_disc(vram)} GB graphics memory"
            + (f" with {cores} CPU cores." if cores else ".")
            + " Enough for the mid-size models.",
        )

    arm_board = machine in ("aarch64", "arm64", "armv7l", "armv8l") and not gpu
    if android or arm_board or (ram < 8 and vram < 4):
        if android:
            why = "This is an Android phone or tablet, so OffGrid keeps it on small models."
        elif arm_board:
            why = (
                "This looks like a small-board computer (for example a Raspberry Pi) "
                "with no graphics chip, so OffGrid keeps it on small models."
            )
        else:
            why = (
                f"Only {_disc(ram)} GB RAM and {_disc(vram)} GB graphics memory "
                "were measured. Smaller models are the safe fit."
            )
        return ("broke_boy", why)

    if vram >= 4 or ram >= 8 or cores >= 4:
        return (
            "starter",
            f"{_disc(ram)} GB RAM, {_disc(vram)} GB graphics memory and {cores} CPU cores"
            + (" with an Apple graphics chip." if apple else ".")
            + " Enough for the starter models.",
        )

    return ("broke_boy", "Low measured memory and no graphics chip, so small models only.")


def model_status(model: Dict[str, Any], tier: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Say whether one model fits, and why not when it does not."""
    ram = _num(raw.get("ram_gb"))
    vram = _num(raw.get("vram_gb"))
    disk = _num(raw.get("disk_free_gb"))
    entry: Dict[str, Any] = {
        "id": model["id"],
        "name": model["name"],
        "disk_gb": model["disk_gb"],
        "ram_gb": model.get("ram_gb", 0.0),
        "note": model.get("note", ""),
        "candidate_only": bool(model.get("candidate_only")),
        "opt_in": bool(model.get("opt_in")),
        "first_run": bool(model.get("first_run")),
        "fits": False,
        "allowed_for_tier": tier in model["tiers"],
        "reason": "",
    }
    if model["id"] == GLIMMER_ID:
        needs_gpu_or_ram = vram >= model["vram_gb"] or ram >= model["ram_gb"]
        if tier != "high":
            entry["reason"] = (
                "Small tiers stay on small models; do not install or promise "
                "it on this machine."
            )
        elif not needs_gpu_or_ram:
            entry["reason"] = (
                "Needs a single 24 GB GPU or a 32 GB memory machine. This machine "
                "does not meet that gate."
            )
        elif disk < model["disk_gb"]:
            entry["reason"] = (
                f"Needs about {_disc(model['disk_gb'])} GB free disk for the manual "
                f"Ollama download; only {_disc(disk)} GB free was measured."
            )
        else:
            entry["fits"] = True
            entry["reason"] = (
                "Meets the High-tier hardware gate, but stays a parked candidate: "
                "OffGrid does not bundle or download it, and a kit sale needs a "
                "passing test on the exact hardware at a fitting context with "
                "measured power."
            )
        return entry

    if not entry["allowed_for_tier"]:
        if model["id"] in ("35b", "80b"):
            entry["reason"] = "High / small-server-room tier only."
        elif model["id"] in ("7b", "12b", "14b"):
            entry["reason"] = "Not for the Broke Boy (phone or Pi) tier; keep small tiers on small models."
        else:
            entry["reason"] = f"Not listed for the {TIER_LABELS.get(tier, tier)} tier."
        return entry
    if ram < model["ram_gb"]:
        entry["reason"] = (
            f"Needs about {_disc(model['ram_gb'])} GB RAM; {_disc(ram)} GB was measured."
        )
        return entry
    if disk < model["disk_gb"]:
        entry["reason"] = (
            f"Needs about {_disc(model['disk_gb'])} GB free disk; "
            f"{_disc(disk)} GB free was measured."
        )
        return entry
    if model.get("opt_in"):
        entry["fits"] = True
        entry["reason"] = "Fits, but is explicit opt-in. OffGrid never selects it for you."
        return entry
    entry["fits"] = True
    entry["reason"] = f"Fits with about {_disc(model['disk_gb'])} GB free disk and {_disc(model['ram_gb'])} GB RAM."
    return entry


def _power_report(power: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    source = dict(power or {})
    budget = _num(source.get("budget_wh") if source.get("budget_wh") is not None else source.get("power_budget_wh"))
    load = _num(source.get("load_w"))
    report: Dict[str, Any] = {
        "budget_wh": budget if budget > 0 else None,
        "load_w": load if load > 0 else None,
        "runtime_hours": None,
        "assumptions": [],
        "note": "",
    }
    if budget <= 0:
        report["note"] = (
            "Not entered. This check does not measure power use, so it makes no "
            "runtime estimate. Add --power-budget-wh and --load-w (your own "
            "numbers) for simple arithmetic."
        )
        return report
    report["assumptions"].append(
        f"Daily energy budget of {_disc(budget)} Wh was entered by you, not measured."
    )
    if load <= 0:
        report["note"] = (
            f"Daily energy budget: {_disc(budget)} Wh (entered by you). Enter the "
            "computer's draw in watts (--load-w) to estimate runtime. OffGrid does "
            "not measure watts."
        )
        return report
    hours = round(budget / load, 1)
    report["runtime_hours"] = hours
    report["assumptions"].append(
        f"Computer draw of {_disc(load)} W was entered by you, not measured."
    )
    report["assumptions"].append(
        "Runtime is simple division: daily budget divided by draw. It ignores "
        "inverter losses, battery depth of discharge, heat and other loads."
    )
    report["note"] = (
        f"About {hours:g} hours at {_disc(load)} W from a {_disc(budget)} Wh budget "
        "(a rough estimate from your entries, not a measurement)."
    )
    return report


def build_report(
    raw: Dict[str, Any],
    power: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Turn one hardware observation into a plain fit report."""
    data = dict(raw or {})
    tier_key, reason = classify_tier(data)
    models = [model_status(model, tier_key, data) for model in MODELS]
    fitting = [item for item in models if item["fits"]]
    recommended_pool = [
        item
        for item in fitting
        if not item["candidate_only"] and not item["opt_in"]
    ]
    recommended: Optional[Dict[str, Any]] = None
    if recommended_pool:
        recommended = max(
            recommended_pool,
            key=lambda item: (item["ram_gb"], item["disk_gb"]),
        )

    first_run: Optional[Dict[str, Any]] = None
    for item in models:
        if item["id"] == "0.5b" and item["fits"]:
            first_run = {
                "id": item["id"],
                "name": item["name"],
                "disk_gb": item["disk_gb"],
                "ram_gb": item["ram_gb"],
            }
            break
    optional_3b = any(
        item["id"] == "3b" and item["fits"] for item in models
    )

    glimmer = next(item for item in models if item["id"] == GLIMMER_ID)

    ram = _num(data.get("ram_gb"))
    vram = _num(data.get("vram_gb"))
    disk_free = _num(data.get("disk_free_gb"))
    disk_total = _num(data.get("disk_total_gb"))
    accelerators = [str(item) for item in (data.get("accelerators") or [])]
    cpu_model = str(data.get("cpu_model") or "").strip()

    limits: List[str] = [
        "This check reads reported hardware numbers only. It does not benchmark speed.",
        "CPU-only machines are slower. Expect a multi-step task to take minutes, not seconds.",
        "Phones and small boards can overheat and drain the battery during long model runs.",
        "Model sizes are download sizes. A model also needs working memory (RAM) to run.",
        "No power draw is measured here. Power notes use only your entered numbers.",
    ]
    if not accelerators:
        limits.append("No graphics chip was detected, so model speed is limited by the CPU.")
    if ram and ram < 8:
        limits.append("Under 8 GB RAM: a 3B model is the realistic ceiling.")
    if disk_free and disk_free < 5:
        limits.append("Under 5 GB free disk: even the 0.5B starter may not fit.")
    limits.append(
        "Meta Muse Glimmer 1.5 is a parked High-tier candidate only. OffGrid does "
        "not bundle it and does not promise it in any kit until testing on the "
        "exact hardware passes at a fitting context with measured power. See "
        "docs/MODEL_KITS.md."
    )

    return {
        "hardware": {
            "os": str(data.get("os") or ""),
            "machine": str(data.get("machine") or ""),
            "cpu_model": cpu_model,
            "cpu_count": int(_num(data.get("cpu_count"), 1)) or 1,
            "ram_gb": ram,
            "gpu": accelerators,
            "vram_gb": vram,
            "disk_free_gb": disk_free,
            "disk_total_gb": disk_total,
            "android": bool(data.get("android")),
        },
        "tier": {
            "key": tier_key,
            "label": TIER_LABELS.get(tier_key, tier_key),
            "summary": TIER_SUMMARIES.get(tier_key, ""),
            "reason": reason,
        },
        "models": models,
        "recommended": recommended,
        "first_run": first_run,
        "first_run_3b_fits": optional_3b,
        "glimmer": {
            "status": "high_tier_candidate_only",
            "fits": bool(glimmer["fits"]),
            "note": glimmer["reason"],
        },
        "power": _power_report(power),
        "honest_limits": limits,
    }


def detect_fit(
    workspace: str = ".",
    refresh: bool = False,
    power: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Measure this machine and return a fit report. Read-only and offline."""
    raw: Dict[str, Any] = {}
    try:
        raw = dict(hardware.observe(str(workspace)))
    except Exception:
        raw = {}
    total_gb = 0.0
    root = Path(workspace or ".").expanduser()
    for candidate in (root, Path.cwd()):
        try:
            usage = shutil.disk_usage(candidate)
        except OSError:
            continue
        total_gb = round(usage.total / (1024 ** 3), 1)
        if not raw.get("disk_free_gb"):
            raw["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
        break
    raw["disk_total_gb"] = total_gb
    if refresh:
        # observe() already reads fresh values; keep the flag for CLI symmetry.
        raw["refreshed"] = True
    return build_report(raw, power=power)


def format_fit_report(report: Dict[str, Any]) -> List[str]:
    """Plain-language lines for a terminal or a first-run wizard."""
    info = report.get("hardware", {})
    tier = report.get("tier", {})
    gpu = info.get("gpu") or []
    if gpu:
        gpu_line = ", ".join(str(item) for item in gpu)
        if info.get("vram_gb"):
            gpu_line += f" ({_disc(_num(info.get('vram_gb')))} GB VRAM)"
    else:
        gpu_line = "none detected (CPU only)"
    cpu_line = f"{info.get('cpu_count', 1)} CPU cores"
    if info.get("cpu_model"):
        cpu_line += f" - {info['cpu_model']}"
    disk_free = _num(info.get("disk_free_gb"))
    disk_total = _num(info.get("disk_total_gb"))
    disk_line = f"{_disc(disk_free)} GB free"
    if disk_total:
        disk_line += f" of {_disc(disk_total)} GB"

    lines: List[str] = [
        "Hardware fit check",
        f"  CPU (processor)      {cpu_line}",
        f"  RAM (working memory) {_disc(_num(info.get('ram_gb')))} GB",
        f"  GPU (graphics chip)  {gpu_line}",
        f"  Storage (free disk)  {disk_line}",
        f"  Power budget         {report.get('power', {}).get('budget_wh') and _disc(_num(report['power']['budget_wh'])) + ' Wh per day (entered by you)' or 'not entered'}",
        "",
        f"  Your tier: {tier.get('label', 'Unknown')}",
        f"    {tier.get('summary', '')}",
        f"    Why: {tier.get('reason', '')}",
        "",
    ]

    recommended = report.get("recommended")
    if recommended:
        lines.append(
            f"  Best listed model for this machine: {recommended['name']} "
            f"(~{_disc(recommended['disk_gb'])} GB download, ~{_disc(recommended['ram_gb'])} GB RAM)"
        )
        if recommended.get("note"):
            lines.append(f"    {recommended['note']}")
    else:
        lines.append(
            "  No listed model is confirmed to fit. Free disk space, or use a "
            "stronger computer on your local network."
        )

    other = [
        item
        for item in report.get("models", [])
        if item.get("fits")
        and not item.get("candidate_only")
        and (not recommended or item["id"] != recommended.get("id"))
    ]
    if other:
        lines.append("  Other models that fit:")
        for item in other:
            suffix = " (explicit opt-in)" if item.get("opt_in") else ""
            lines.append(
                f"    - {item['name']} (~{_disc(item['disk_gb'])} GB download, "
                f"~{_disc(item['ram_gb'])} GB RAM){suffix}"
            )

    blocked = [
        item
        for item in report.get("models", [])
        if not item.get("fits") and not item.get("candidate_only")
    ]
    if blocked:
        lines.append("  Models that do not fit here:")
        for item in blocked:
            lines.append(f"    - {item['name']}: {item['reason']}")

    glimmer = report.get("glimmer", {})
    lines.append("")
    lines.append("  Glimmer 1.5: High-tier candidate only.")
    lines.append(f"    {glimmer.get('note', '')}")

    first = report.get("first_run")
    lines.append("")
    if first:
        lines.append(
            f"  First-run starter that fits: {first['name']} "
            f"(about {_disc(first['disk_gb'])} GB download)."
        )
        if report.get("first_run_3b_fits"):
            lines.append(
                "    The 3B model also fits if you want more capability and can wait longer."
            )
    else:
        lines.append(
            "  No first-run starter is confirmed to fit. Free some disk space first."
        )

    power = report.get("power", {})
    lines.append("")
    lines.append(f"  Power: {power.get('note', '')}")
    for assumption in power.get("assumptions", []):
        lines.append(f"    Assumption: {assumption}")

    lines.append("")
    lines.append("  Honest limits:")
    for limit in report.get("honest_limits", []):
        lines.append(f"    - {limit}")
    return lines
