"""Plain-language first run for a person who is not a technician.

The goal: a fresh install to the first successful chat in about ten minutes.
This module checks the computer with the fit checker, picks a model that fits,
and states one clear status:

  * "You are protected." - a local model answers and nothing leaves this machine
  * "You are not protected yet." - with the one next step to get there

Every technical word used in the flow has a plain definition. Nothing here
downloads, starts, or sends anything. Standard library only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import fit_check, hardware
from .config import Config
from .providers import discover, is_loopback

PLAIN_DEFINITIONS: Dict[str, str] = {
    "Local model": "The AI program that runs on this computer. Your chats stay on this machine.",
    "Model server": "The small program on this computer that runs the model and answers requests.",
    "RAM": "Your computer's short-term working memory. The model needs enough free RAM to run.",
    "GPU": "The graphics chip. It can make a model run faster.",
    "VRAM": "The graphics chip's own memory. It is separate from main RAM.",
    "Storage": "Free space on your disk. The model file must fit there.",
    "Tier": "A size group for this computer: Broke Boy (phone or Pi), Starter, Mid, or High.",
    "Telemetry": "Automatic sending of usage data to someone else. OffGrid does not do this.",
    "Protected": (
        "OffGrid is using a model on this computer alone: no account, no cloud, "
        "no telemetry. It does not make the computer safe from malware, theft, "
        "or another person using it."
    ),
}

CAVEAT = (
    "Protected here means your chats stay on this machine. It does not make the "
    "computer secure against malware, theft or someone else using it."
)


def _local_only(config: Config) -> Dict[str, Any]:
    """Check the configured endpoints against the loopback-only rule."""
    configured: List[str] = []
    endpoint = str(getattr(config, "endpoint", "") or "").strip()
    if endpoint:
        configured.append(endpoint)
    for item in getattr(config, "endpoints", ()) or ():
        text = str(item or "").strip()
        if text:
            configured.append(text)
    remote = [item for item in configured if not is_loopback(item)]
    return {
        "ok": not remote,
        "configured": configured,
        "remote": remote,
        "allow_remote": bool(getattr(config, "allow_remote", False)),
    }


def plain_status(
    config: Config,
    workspace: Optional[Path] = None,
    *,
    servers: Optional[List[Any]] = None,
    probe: Optional[Callable[[Config], List[Any]]] = None,
) -> Dict[str, Any]:
    """Return a plain protected / not-yet verdict that matches real behavior."""
    local = _local_only(config)
    if servers is None:
        try:
            scanner = discover if probe is None else probe
            servers = list(scanner(config))
        except Exception:
            servers = []
    server_list: List[Dict[str, str]] = []
    for entry in servers or []:
        try:
            endpoint, names = entry[0], entry[1]
        except (TypeError, IndexError):
            endpoint, names = str(entry), []
        server_list.append(
            {
                "endpoint": str(endpoint),
                "model": str(names[0]) if names else "",
            }
        )
    has_model = bool(server_list)

    checks = [
        {
            "id": "local_endpoint",
            "label": "Local model only",
            "ok": local["ok"],
            "plain": (
                "No remote model address is configured."
                if local["ok"]
                else "A remote model address is configured. Your prompts could leave this machine."
            ),
        },
        {
            "id": "model_server",
            "label": "A model answers on this computer",
            "ok": has_model,
            "plain": (
                "A local model server answered on this computer."
                if has_model
                else "No local model server answered on this computer yet."
            ),
        },
        {
            "id": "no_account",
            "label": "No account or API key",
            "ok": True,
            "plain": "No account or sign-in is needed for local use.",
        },
        {
            "id": "no_telemetry",
            "label": "No telemetry",
            "ok": True,
            "plain": "OffGrid sends no usage data and has no telemetry.",
        },
    ]
    protected = bool(local["ok"] and has_model)
    if protected:
        headline = "You are protected."
        detail = (
            "OffGrid is using a model on this computer for chats; chat prompts stay on this machine. "
            "Optional online features such as research, council, fleet, or hub sync run only when you turn them on."
        )
        next_step = (
            "Send one test message in Studio or with `offgrid chat`. That is your first success."
        )
    else:
        headline = "You are not protected yet."
        if not local["ok"]:
            detail = (
                "A remote model address is configured, so prompts could leave this machine."
            )
            next_step = (
                "Remove the remote endpoint from your config (or unset allow_remote), "
                "then run `offgrid first-run` again."
            )
        else:
            detail = "No local model is answering on this computer yet."
            starter = (
                "double-click OffGrid.command (macOS), OffGrid.bat (Windows) or run "
                "./OffGrid.sh (Linux), then choose the starter model (about 0.4 GB)"
            )
            next_step = (
                f"Start a local model: {starter}. When it is ready, send one test "
                "message in Studio or with `offgrid chat`."
            )
    return {
        "verdict": "protected" if protected else "not_yet",
        "protected": protected,
        "headline": headline,
        "detail": detail,
        "next_step": next_step,
        "caveat": CAVEAT,
        "servers": server_list,
        "checks": checks,
    }


def run_first_run(
    config: Config,
    workspace: Optional[Path] = None,
    *,
    out: Callable[[str], None] = print,
    probe: Optional[Callable[[Config], List[Any]]] = None,
    servers: Optional[List[Any]] = None,
    raw_hardware: Optional[Dict[str, Any]] = None,
    power: Optional[Dict[str, Any]] = None,
    as_json: bool = False,
    fit_report: Optional[Dict[str, Any]] = None,
) -> int:
    """Run the plain-language first-run flow. Exit 0 only when protected."""
    root = Path(workspace) if workspace is not None else Path(config.workspace or ".")
    if fit_report is None:
        if raw_hardware is None:
            try:
                raw = dict(hardware.observe(str(root)))
            except Exception:
                raw = {}
            import shutil

            try:
                usage = shutil.disk_usage(root if root.exists() else Path.cwd())
                raw["disk_total_gb"] = round(usage.total / (1024 ** 3), 1)
                if not raw.get("disk_free_gb"):
                    raw["disk_free_gb"] = round(usage.free / (1024 ** 3), 1)
            except OSError:
                pass
        else:
            raw = dict(raw_hardware)
        fit_report = fit_check.build_report(raw, power=power)
    status = plain_status(config, workspace=root, servers=servers, probe=probe)
    starter = fit_report.get("first_run")
    protected = bool(status.get("protected"))

    steps: List[Dict[str, Any]] = []
    steps.append(
        {
            "step": 1,
            "title": "Check this computer",
            "tier": fit_report.get("tier", {}),
            "recommended": fit_report.get("recommended"),
            "plain": (
                f"Your tier is {fit_report.get('tier', {}).get('label', 'Unknown')}. "
                f"{fit_report.get('tier', {}).get('reason', '')}"
            ),
        }
    )
    if status.get("servers"):
        model_name = status["servers"][0].get("model") or "the model your server reports"
        step2 = (
            f"Use the local model that is already answering: {model_name} at "
            f"{status['servers'][0].get('endpoint', '')}."
        )
    elif starter:
        step2 = (
            f"Use the starter model that fits: {starter['name']} (about "
            f"{fit_check._disc(starter['disk_gb'])} GB download). "
            "Double-click OffGrid.command (macOS), OffGrid.bat (Windows) or run "
            "./OffGrid.sh (Linux), then click to download the starter model. "
            "The chat page opens when it is ready."
        )
        if fit_report.get("first_run_3b_fits"):
            step2 += " The 3B model also fits as a larger choice (about 2 GB)."
    else:
        step2 = (
            "No starter model is confirmed to fit. Free some disk space, then run "
            "`offgrid first-run` again."
        )
    steps.append(
        {
            "step": 2,
            "title": "Pick a model that fits",
            "starter": starter,
            "servers": status.get("servers"),
            "plain": step2,
        }
    )
    steps.append(
        {
            "step": 3,
            "title": "Check your status",
            "verdict": status.get("verdict"),
            "headline": status.get("headline"),
            "detail": status.get("detail"),
            "next_step": status.get("next_step"),
            "plain": f"{status.get('headline')} {status.get('detail')} {status.get('next_step')}",
        }
    )

    payload = {
        "ready": protected,
        "verdict": status.get("verdict"),
        "headline": status.get("headline"),
        "fit": fit_report,
        "status": status,
        "steps": steps,
        "definitions": dict(PLAIN_DEFINITIONS),
        "exit_code": 0 if protected else 1,
    }
    if as_json:
        out(json.dumps(payload, indent=2))
        return payload["exit_code"]

    out("")
    out("  OffGrid first run")
    out("  Goal: fresh install to your first chat in about 10 minutes.")
    out("  A slow internet connection can take longer. The starter model is about 0.4 GB.")
    out("")
    out("  Step 1 of 3: Check this computer")
    for line in fit_check.format_fit_report(fit_report):
        out("  " + line if line else "")
    out("")
    out("  Step 2 of 3: Pick a model that fits")
    out(f"    {step2}")
    out("")
    out("  Step 3 of 3: Check your status")
    out(f"    {status['headline']}")
    out(f"    {status['detail']}")
    out(f"    Next step: {status['next_step']}")
    out("")
    out("  What the words mean")
    for term, meaning in PLAIN_DEFINITIONS.items():
        out(f"    {term}: {meaning}")
    out("")
    return 0 if protected else 1
