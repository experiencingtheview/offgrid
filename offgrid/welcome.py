"""A guided first-run tour for people who are new to OffGrid.

The tour asks two plain questions: what kind of place this is, and what to
call it. It saves one private place plan (``.offgrid/home.json`` by default)
after an explicit confirmation. It does not turn on any camera, drone,
microphone or controller, does not call a model, does not use the network and
does not create an evidence ledger or security state.

Every prompt accepts ``0`` (also ``q``, ``quit`` or ``exit``) to stop. Ending
input or pressing Ctrl-C stops the same way. Nothing is saved until the final
confirmation, and the final screen says what changed and how to undo it.

The CLI entry point is ``offgrid home welcome``. ``ask`` and ``out`` are
injectable so tests and other local front ends can drive the same flow.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, List, Optional

from .homestead import (
    PROFILES,
    PROFILE_KEYS,
    build_plan,
    clean_name,
    describe_plan,
    load_plan,
    save_plan,
)

DEFAULT_HOME_FILE = ".offgrid/home.json"
STOP_WORDS = frozenset({"0", "q", "quit", "exit"})
STOP_LINE = "Stopped. Nothing else was changed."
WELCOME_NOTE = (
    "The guided tour saves a local place plan only. It turns nothing on and "
    "uses no network."
)

Ask = Callable[[str], str]
Out = Callable[[str], Any]


def _home_plan_path(config: Any, workspace: Any) -> Path:
    raw = str(getattr(config, "home_file", DEFAULT_HOME_FILE) or DEFAULT_HOME_FILE)
    root = getattr(workspace, "root", workspace)
    return Path(root) / raw


def _ask(ask: Ask, prompt: str) -> Optional[str]:
    """Ask one question. Return the stripped answer, or None when stopped."""
    try:
        answer = ask(prompt)
    except (EOFError, KeyboardInterrupt):
        return None
    if answer is None:
        return None
    text = str(answer).strip()
    if text.lower() in STOP_WORDS:
        return None
    return text


def _security_lines(config: Any) -> List[str]:
    """Plain security status. Read-only; never creates security state."""
    try:
        from .keyrotation import SecurityGuard

        summary = SecurityGuard(config).summary()
    except Exception as exc:  # noqa: BLE001 - the tour must not crash on status
        return [
            "Security: status is unavailable (" + str(exc)[:120] + "). "
            "Run offgrid security status after the tour."
        ]
    if not summary.get("state_ok", True):
        return [
            "Security: the local security state is unreadable, so OffGrid fails closed. "
            "Run offgrid security status, check the machine, then rotate keys with "
            "offgrid security rotate if it stays unreadable."
        ]
    if summary.get("locked_down"):
        reason = str(summary.get("lockdown_reason") or "security lockdown").strip()
        return [
            f"Security: LOCKDOWN is ON ({reason}). Run offgrid security status, check "
            "the machine, then run offgrid security unlock."
        ]
    generation = int(summary.get("generation", 0) or 0)
    rotations = int(summary.get("rotation_count", 0) or 0)
    decoys = int(summary.get("decoys_active", 0) or 0)
    return [
        f"Security: normal. Keys are generation {generation}, with {rotations} "
        f"rotation(s) and {decoys} decoy key(s) armed. Lockdown is off."
    ]


def _show_existing(out: Out, existing: Any) -> None:
    out("")
    out("A saved place plan already exists:")
    for line in describe_plan(existing):
        out(line)
    out("")
    out("Press Enter at each question to keep the current choices, or type new ones.")


def _final_screen(
    out: Out,
    config: Any,
    plan_path: Path,
    *,
    changed: bool,
) -> None:
    out("")
    out("What just happened:")
    if changed:
        out(f"  - Saved the place plan at {plan_path}.")
        out("  - No camera, drone, microphone, controller or network was turned on.")
        out("  - No evidence ledger or security keys were created by this tour.")
        out(f"To undo: delete {plan_path} or run offgrid home setup again.")
    else:
        out(f"  - Kept the saved place plan at {plan_path}. Nothing was changed.")
        out("To undo: nothing to undo; the saved plan was kept as it was.")
    out("")
    for line in _security_lines(config):
        out(line)
    out("")
    out("Next steps:")
    out("  - Add the offline starter guides: offgrid library guides --install")
    out("  - Check the model and setup: offgrid doctor")
    out("  - Open the numbered menu: offgrid home menu")
    out("  - Read the plain guide: offgrid home guide")
    out("")
    out("Closing the window stops the tour. Nothing else was changed.")


def run_welcome(
    config: Any,
    workspace: Any,
    ask: Ask = input,
    out: Out = print,
    ui: Any = None,
) -> int:
    """Run the plain first-run tour. Return 0 on success or a graceful stop.

    Return 2 only when saving the place plan fails. In that case the previous
    plan (if any) is left as it was and the message says so.
    """
    del ui  # plain text on purpose; colour and styling are not used here
    plan_path = _home_plan_path(config, workspace)
    existing = load_plan(plan_path)

    out("Welcome to OffGrid.")
    out("OffGrid is free and local. It works offline and needs no account.")
    out(
        "This short tour asks the kind of place this is and a name for it. "
        "It saves a local place plan only."
    )
    out(
        "It does not turn on a camera, drone, microphone or controller. "
        "It does not call a model or use the network."
    )
    out(
        "Type 0 at any time to stop. Nothing is saved until you confirm at the end."
    )
    if existing is not None:
        _show_existing(out, existing)

    out("")
    started = False
    while not started:
        answer = _ask(ask, "Press Enter to begin, or type 0 to stop: ")
        if answer is None:
            out(STOP_LINE)
            return 0
        if answer.strip().lower() in ("", "1", "y", "yes"):
            started = True
            continue
        out("Type Enter to begin, or 0 to stop.")

    profile_default = existing.profile if existing is not None else "room"
    name_default = existing.name if existing is not None else ""

    while True:
        out("")
        out("What kind of place is this?")
        for index, key in enumerate(PROFILE_KEYS, 1):
            info = PROFILES[key]
            out(f"  {index}. {key}: {info.label} - {info.summary}")

        while True:
            raw = _ask(
                ask,
                f"Type a number or name (Enter = {profile_default}): ",
            )
            if raw is None:
                out(STOP_LINE)
                return 0
            choice = raw.strip().lower()
            if not choice:
                profile = profile_default
                break
            if choice.isdigit() and 1 <= int(choice) <= len(PROFILE_KEYS):
                profile = PROFILE_KEYS[int(choice) - 1]
                break
            if choice in PROFILES:
                profile = choice
                break
            out(
                "Please type a number from 1 to "
                f"{len(PROFILE_KEYS)}, a profile name, or 0 to stop."
            )

        info = PROFILES[profile]
        out(f"Place type: {info.label} ({profile}).")
        out("  " + info.summary)

        default_label = name_default if name_default else "no name"
        raw = _ask(
            ask,
            f"What do you call this place? (optional, Enter = {default_label}): ",
        )
        if raw is None:
            out(STOP_LINE)
            return 0
        cleaned = clean_name(raw) if raw else ""
        chosen_name = cleaned if cleaned else name_default

        storage = None
        keep_days = None
        if existing is not None and existing.profile == profile:
            storage = existing.footage_cycle_gb
            keep_days = existing.footage_keep_days
        try:
            candidate = build_plan(
                profile,
                name=chosen_name,
                storage_gb=storage,
                keep_days=keep_days,
                created=existing.created if existing is not None else 0.0,
            )
        except ValueError as exc:
            out(f"Could not prepare the place plan: {exc}")
            out("Nothing was changed.")
            return 2

        unchanged = bool(
            existing is not None
            and existing.profile == candidate.profile
            and existing.name == candidate.name
            and existing.footage_cycle_gb == candidate.footage_cycle_gb
            and existing.footage_keep_days == candidate.footage_keep_days
        )

        out("")
        out("Ready to save:")
        out(f"  file:    {plan_path}")
        out(
            f"  place:   {candidate.name or PROFILES[candidate.profile].label} "
            f"({candidate.profile})"
        )
        out(f"  profile: {PROFILES[candidate.profile].label}")
        out(
            "  footage: cycle within "
            f"{candidate.footage_cycle_gb} GB, keep saved event clips "
            f"{candidate.footage_keep_days} day(s)"
        )
        out("This does NOT turn on a camera, drone, microphone or controller.")
        out("This does NOT create an evidence ledger or security keys.")
        if unchanged:
            out("This matches the saved plan, so no file changes are needed.")

        decision = ""
        while True:
            raw = _ask(ask, "Save this plan? Enter = yes, n = go back, 0 = stop: ")
            if raw is None:
                out(STOP_LINE)
                return 0
            confirm = raw.strip().lower()
            if confirm in ("", "y", "yes", "1"):
                decision = "save"
                break
            if confirm in ("n", "no", "back"):
                decision = "back"
                break
            out("Type Enter to save, n to go back, or 0 to stop.")

        if decision == "back":
            profile_default = profile
            name_default = candidate.name
            out("Going back. No file was changed.")
            continue

        if unchanged:
            out(f"Kept the saved place plan at {plan_path}. Nothing was changed.")
            _final_screen(out, config, plan_path, changed=False)
            return 0

        try:
            save_plan(plan_path, candidate)
        except (OSError, ValueError) as exc:
            out(f"Could not save the place plan: {exc}")
            out(
                "Nothing was changed. Check the folder permissions or the path, "
                "then try again."
            )
            return 2

        out(f"Saved {plan_path}.")
        if existing is not None:
            out("This replaced the earlier place plan.")
        out(f"To undo: delete that file ({plan_path}) or run offgrid home setup again.")
        _final_screen(out, config, plan_path, changed=True)
        return 0
