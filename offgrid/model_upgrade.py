"""Safe model upgrades: offered, never forced.

Rules:

  * A better model is *offered* by the picker, never forced on the user.
      * The new model installs **alongside** the old one.  The old file is kept.
      ``stage`` records the choice; the model file is downloaded by the setup
      installer or by hand into the models folder (this module never deletes
      anything).
  * Before the new model becomes the default it must pass a self-test on the
    real hardware: it must load, reach a usable speed, stay inside the RAM
    headroom, stay inside the temperature limit, and pass real OffGrid tasks.
  * The default changes only on a pass.  On a fail the old model stays active
    and the failed model is not offered again until it is cleared.
  * The old model is a one-tap rollback (``rollback``).
  * A promoted model that misbehaves (crash, thermal, bad answers) reverts to
    the old model automatically (``report_misbehavior``).

State lives in ``<workspace>/.offgrid/model-upgrades.json``.  All functions
take plain data so the self-test numbers can come from real probes or from a
test harness; the thresholds are explicit and listed in the result.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .hardware import Capability
from .model_picker import BY_KEY, LADDER, fits_properly, ladder_keys

SCHEMA = 1
STATE_FILE = Path(".offgrid") / "model-upgrades.json"

# Self-test limits.  A model must pass every check to become the default.
LIMITS: Dict[str, float] = {
    "min_tokens_per_sec": 1.0,      # usable, not just loading
    "max_load_seconds": 90.0,       # phone cold load measured at 13.7 s
    "max_ram_fraction": 0.90,       # leave at least 10% of real RAM free
    "max_temp_c": 40.0,             # device/battery temperature ceiling
}

# The staged model's own rung guardrails override the speed/heat limits, so a
# 1.5B or 0.5B that passes the picker guardrail can also pass its self-test.
MODEL_SELF_TEST_LIMITS: Dict[str, Dict[str, float]] = {
    "0.5b": {"min_tokens_per_sec": 0.4, "max_temp_c": 45.0},
    "1.5b": {"min_tokens_per_sec": 0.7, "max_temp_c": 42.0},
    "2b": {"min_tokens_per_sec": 1.0, "max_temp_c": 40.0},
    "3b": {"min_tokens_per_sec": 1.0, "max_temp_c": 40.0},
}

# Reversibility: any one of these kinds reverts at once; ordinary errors need
# ``threshold`` in a row.
IMMEDIATE_REVERT_KINDS = ("crash", "thermal", "unsafe", "load_failed")
DEFAULT_ERROR_THRESHOLD = 2


class UpgradeError(ValueError):
    """Raised when an upgrade step is asked for out of order or is unsafe."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def state_path(workspace: str | Path) -> Path:
    return Path(workspace) / STATE_FILE


def empty_state() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "active": None,
        "rollback_target": None,
        "installed": {},
        "pending": None,
        "blocked": {},
        "failure_streak": 0,
        "history": [],
    }


def load_state(workspace: str | Path) -> Dict[str, Any]:
    path = state_path(workspace)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_state()
    if not isinstance(raw, dict):
        return empty_state()
    state = empty_state()
    for key in ("active", "rollback_target", "pending"):
        if isinstance(raw.get(key), (str, dict)) or raw.get(key) is None:
            state[key] = raw.get(key)
    for key in ("installed", "blocked"):
        if isinstance(raw.get(key), dict):
            state[key] = dict(raw[key])
    if isinstance(raw.get("history"), list):
        state["history"] = [item for item in raw["history"] if isinstance(item, dict)][-50:]
    try:
        state["failure_streak"] = int(raw.get("failure_streak") or 0)
    except (TypeError, ValueError):
        state["failure_streak"] = 0
    return state


def save_state(workspace: str | Path, state: Mapping[str, Any]) -> Path:
    path = state_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(dict(state), indent=2, sort_keys=True) + "\n"
    handle, temp_name = tempfile.mkstemp(
        prefix=".model-upgrades-", suffix=".json", dir=str(path.parent)
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
        try:
            os.chmod(temp_name, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return path


def _record(state: Dict[str, Any], action: str, model: str, detail: str) -> None:
    history = state.setdefault("history", [])
    history.append({"at": _now(), "action": action, "model": model, "detail": detail})
    del history[:-50]


def active_model(workspace: str | Path) -> Optional[Dict[str, Any]]:
    """Return the promoted active model from the upgrade state, or None.

    The chat runtime reads this so a promoted model becomes the model selected
    by the hub.  With no promoted upgrade the setup default is used.  The
    model name is the installed file's base name when it is known; a named
    model in the workspace registry can also match the key, label or file.
    """

    state = load_state(workspace)
    raw = state.get("active")
    if not isinstance(raw, str) or not raw.strip():
        return None
    key = raw.strip().lower()
    model = BY_KEY.get(key)
    if model is None:
        return None
    installed = state.get("installed") or {}
    saved = installed.get(key) if isinstance(installed, dict) else None
    if not isinstance(saved, dict):
        saved = {}
    file_name = str(saved.get("file") or model.get("file") or "").strip()
    return {
        "model_key": key,
        "label": str(saved.get("label") or model.get("label") or key),
        "file": file_name,
        "model": Path(file_name).name if file_name else "",
        "source": "upgrade-state",
        "rollback_target": state.get("rollback_target") or None,
    }


def _rung(model_key: str) -> int:
    for index, item in enumerate(LADDER):
        if item["key"] == model_key:
            return index
    return -1


def offer(
    workspace: str | Path,
    capability: Capability,
) -> Dict[str, Any]:
    """Offer the best bundled model that runs properly here and is not active.

    Never forces: returns ``available: False`` with a plain reason when there
    is nothing better to offer.  Candidate models (not bundled) are never
    offered.
    """

    current = load_state(workspace)
    active = str(current.get("active") or "") or None
    blocked = current.get("blocked") or {}
    best: Optional[Dict[str, Any]] = None
    for model in LADDER:
        if model.get("candidate"):
            continue
        key = model["key"]
        if key == active or key in blocked:
            continue
        if active and _rung(key) <= _rung(active):
            continue
        check = fits_properly(key, capability)
        if not check["fits"]:
            continue
        best = {
            "model_key": key,
            "label": model["label"],
            "file_gb": model["file_gb"],
            "working_ram_gb": model["working_ram_gb"],
            "disk_needed_gb": model["disk_needed_gb"],
            "can": list(model["can"]),
            "cannot": list(model["cannot"]),
        }
    if best is None:
        reason = (
            "No better model runs properly on this device. "
            + (
                "The current model stays the default."
                if active
                else "Use 'offgrid models pick' to see what fits."
            )
        )
        return {
            "available": False,
            "forced": False,
            "active": active,
            "reason": reason,
            "plain": [reason, "Nothing will be downloaded or changed without your go-ahead."],
        }
    how = (
        "Install the new model alongside the old one, run the self-test on this "
        "hardware, and switch the default only if every check passes. The old "
        "model stays for one-tap rollback."
    )
    best.update(
        {
            "available": True,
            "forced": False,
            "active": active,
            "kept_model": active,
            "how": how,
            "plain": [
                (
                    f"Offered upgrade: {best['label']} ({best['file_gb']:.2f} GB download, "
                    f"about {best['working_ram_gb']:.1f} GB working RAM)."
                ),
                how,
                "Nothing is downloaded until you stage it: offgrid upgrade stage "
                + best["model_key"],
            ],
        }
    )
    return best


def stage(
    workspace: str | Path,
    model_key: str,
    capability: Capability,
    *,
    file_path: str = "",
) -> Dict[str, Any]:
    """Stage a new model alongside the active one (no default change yet)."""

    key = str(model_key or "").strip().lower()
    model = BY_KEY.get(key)
    if model is None:
        raise UpgradeError(
            f"unknown model '{model_key}'; choose from: {', '.join(ladder_keys())}"
        )
    if model.get("candidate"):
        raise UpgradeError(
            f"{model['label']} is a candidate only; OffGrid does not auto-install it"
        )
    check = fits_properly(key, capability)
    if not check["fits"]:
        raise UpgradeError(
            "This model does not run properly on this device: " + "; ".join(check["reasons"])
        )
    state = load_state(workspace)
    active = state.get("active")
    if key == active:
        raise UpgradeError(f"{model['label']} is already the active model")
    if key in (state.get("blocked") or {}):
        raise UpgradeError(
            f"{model['label']} failed its self-test here before: "
            f"{state['blocked'][key]}. Clear it with 'offgrid upgrade retry {key}'."
        )
    pending = state.get("pending")
    if isinstance(pending, dict) and pending.get("model_key") != key:
        raise UpgradeError(
            f"{pending.get('model_key')} is already staged and waiting for its self-test; "
            "promote it, roll it back, or stage it again"
        )
    installed = state.setdefault("installed", {})
    if isinstance(active, str) and active and active not in installed:
        # The setup default was not recorded by an upgrade yet: keep it listed
        # so the old model is visibly kept for one-tap rollback.
        old = BY_KEY.get(active) or {}
        installed[active] = {
            "file": str(old.get("file") or ""),
            "label": str(old.get("label") or active),
            "gb": float(old.get("file_gb") or 0.0),
            "added": _now(),
            "kept_for_rollback": False,
        }
    installed[key] = {
        "file": str(file_path or model["file"]),
        "label": model["label"],
        "gb": model["file_gb"],
        "added": _now(),
        "kept_for_rollback": False,
    }
    state["pending"] = {
        "model_key": key,
        "label": model["label"],
        "staged_at": _now(),
        "self_test": None,
    }
    _record(
        state,
        "stage",
        key,
        f"kept {active or 'none'} as active; new model installed alongside",
    )
    save_state(workspace, state)
    file_name = str(file_path or model["file"] or "").strip()
    if file_name:
        install_line = (
            f"Download {file_name} into the models folder, then run the self-test "
            "on this hardware. The default changes only if every check passes."
        )
    else:
        install_line = (
            "Install the model file into the models folder by hand, then run the "
            "self-test on this hardware. The default changes only if every check passes."
        )
    return {
        "staged": key,
        "label": model["label"],
        "active": active,
        "kept_model": active,
        "self_test": None,
        "plain": [
            (
                f"Staged {model['label']} to install alongside the current model "
                f"({active or 'none'}). The old model file is kept."
            ),
            "This step recorded the choice; no model file was downloaded and the current default has not changed.",
            install_line,
        ],
    }


def evaluate_self_test(
    measurements: Mapping[str, Any],
    *,
    phone: bool = False,
    limits: Optional[Mapping[str, float]] = None,
    model_key: str = "",
) -> Dict[str, Any]:
    """Score a self-test from measured numbers.  Every check must pass."""

    applied = dict(LIMITS)
    rung = MODEL_SELF_TEST_LIMITS.get(str(model_key or "").strip().lower())
    if rung:
        applied.update(rung)
    if limits:
        for key, value in limits.items():
            if key in applied:
                applied[key] = float(value)

    def _number(name: str) -> Optional[float]:
        value = measurements.get(name)
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    checks: List[Dict[str, Any]] = []

    def _add(name: str, passed: bool, measured: Any, limit: Any, detail: str) -> None:
        checks.append(
            {
                "name": name,
                "passed": bool(passed),
                "measured": measured,
                "limit": limit,
                "detail": detail,
            }
        )

    # 1. Load: it must start and answer, not just sit in RAM.
    loaded = bool(measurements.get("loaded", True)) and not bool(
        measurements.get("load_failed", False)
    )
    load_seconds = _number("load_seconds")
    load_ok = loaded
    if loaded and load_seconds is not None:
        load_ok = load_seconds <= applied["max_load_seconds"]
    _add(
        "load",
        load_ok,
        {"loaded": loaded, "seconds": load_seconds},
        f"<= {applied['max_load_seconds']:.0f} s",
        (
            "model loaded"
            if load_ok
            else ("model did not load" if not loaded else "model took too long to load")
        ),
    )

    # 2. Speed: usable tokens per second, not a loader that never answers.
    tps = _number("tokens_per_sec")
    speed_ok = tps is not None and tps >= applied["min_tokens_per_sec"]
    _add(
        "speed",
        speed_ok,
        tps,
        f">= {applied['min_tokens_per_sec']:.1f} tokens/sec",
        "usable speed" if speed_ok else "too slow or not measured",
    )

    # 3. RAM: peak working memory must stay inside real RAM with headroom.
    peak = _number("ram_peak_gb")
    total = _number("ram_total_gb")
    ram_ok = False
    ram_detail = "RAM use was not measured"
    if peak is not None and total is not None and total > 0:
        ram_ok = peak <= total * applied["max_ram_fraction"]
        ram_detail = (
            f"peak {peak:.2f} GB of {total:.2f} GB real RAM"
            + ("" if ram_ok else " leaves too little headroom")
        )
    _add(
        "ram",
        ram_ok,
        {"peak_gb": peak, "total_gb": total},
        f"peak <= {applied['max_ram_fraction'] * 100:.0f}% of real RAM",
        ram_detail,
    )

    # 4. Temperature: stay under the device temperature limit.
    temp = _number("temperature_c")
    temp_ok = temp is not None and temp <= applied["max_temp_c"]
    _add(
        "temperature",
        temp_ok,
        temp,
        f"<= {applied['max_temp_c']:.0f} C",
        "safe temperature" if temp_ok else "too hot or not measured",
    )

    # 5. Real OffGrid tasks.
    passed_raw = measurements.get("tasks_passed")
    total_raw = measurements.get("tasks_total")
    try:
        tasks_passed = int(passed_raw)
        tasks_total = int(total_raw)
    except (TypeError, ValueError):
        tasks_passed, tasks_total = 0, 0
    tasks_ok = tasks_total >= 1 and tasks_passed == tasks_total
    _add(
        "tasks",
        tasks_ok,
        {"passed": tasks_passed, "total": tasks_total},
        "all tasks pass (at least 1)",
        (
            f"{tasks_passed}/{tasks_total} OffGrid tasks passed"
            if tasks_total
            else "no OffGrid tasks were run"
        ),
    )

    failed = [check["name"] for check in checks if not check["passed"]]
    return {
        "passed": not failed,
        "failed": failed,
        "checks": checks,
        "limits": applied,
        "phone": bool(phone),
        "measured_at": _now(),
    }


def record_self_test(
    workspace: str | Path,
    measurements: Mapping[str, Any],
    *,
    phone: bool = False,
    limits: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Evaluate the self-test for the staged model and keep the old default on fail."""

    state = load_state(workspace)
    pending = state.get("pending")
    if not isinstance(pending, dict) or not pending.get("model_key"):
        raise UpgradeError("no model is staged; stage one with 'offgrid upgrade stage KEY'")
    key = str(pending["model_key"])
    result = evaluate_self_test(
        measurements, phone=phone, limits=limits, model_key=key
    )
    pending["self_test"] = result
    state["pending"] = pending
    label = pending.get("label") or BY_KEY.get(key, {}).get("label") or key
    old = state.get("active")
    if result["passed"]:
        result["active"] = old
        result["reverted"] = False
        result["plain"] = [
            f"{label} passed every self-test check on this hardware.",
            (
                f"The old model ({old}) is still the default until you promote "
                "the new one: offgrid upgrade promote"
                if old
                else "Promote it with: offgrid upgrade promote"
            ),
        ]
        _record(state, "self-test-pass", key, "all checks passed; ready to promote")
    else:
        failed = ", ".join(result["failed"])
        state["blocked"][key] = f"self-test failed: {failed}"
        result["active"] = old
        result["reverted"] = True
        result["action"] = "kept the old model as the default"
        result["plain"] = [
            f"{label} failed the self-test: {failed}.",
            (
                f"The old model ({old}) stays the default; {key} is blocked from "
                "being offered again."
                if old
                else f"{key} is blocked from being offered again."
            ),
            f"After a fix, clear it with: offgrid upgrade retry {key}",
        ]
        _record(state, "self-test-fail", key, f"failed: {failed}; old model stays default")
    save_state(workspace, state)
    return result


def run_self_test(
    workspace: str | Path,
    probe: Any,
    *,
    phone: bool = False,
    limits: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Run an injected self-test probe for the staged model and record it.

    ``probe`` is either a mapping of measurements or a callable
    ``probe(model_key, active_model)`` that starts the staged model through a
    real or simulated harness and returns measurements.  If the probe raises
    or returns something other than a mapping, the run is recorded as a load
    failure: the old model stays active, the candidate is blocked, and no
    exception escapes.  ``record_self_test`` still scores every check.
    """

    state = load_state(workspace)
    pending = state.get("pending")
    if not isinstance(pending, dict) or not pending.get("model_key"):
        raise UpgradeError("no model is staged; stage one with 'offgrid upgrade stage KEY'")
    key = str(pending["model_key"])
    active = state.get("active")
    probe_error = ""
    if callable(probe):
        try:
            measurements = probe(key, active)
        except Exception as exc:  # noqa: BLE001 - a crash must fall back safely
            probe_error = f"probe failed: {type(exc).__name__}: {exc}"[:240]
            measurements = {}
    else:
        measurements = probe
    if not isinstance(measurements, Mapping) or probe_error:
        if not probe_error:
            probe_error = "probe did not return a measurements mapping"
        safe = dict(measurements) if isinstance(measurements, Mapping) else {}
        safe.update(
            {
                "loaded": False,
                "load_failed": True,
                "tasks_passed": 0,
                "tasks_total": 0,
            }
        )
        measurements = safe
    result = record_self_test(
        workspace, measurements, phone=phone, limits=limits
    )
    if probe_error:
        result["probe_error"] = probe_error
    label = pending.get("label") or BY_KEY.get(key, {}).get("label") or key
    result["fallback"] = {
        "used": not bool(result.get("passed")),
        "active": result.get("active"),
        "candidate": key,
        "blocked": key in (load_state(workspace).get("blocked") or {}),
        "plain": (
            f"Self-test failed, so the old model ({result.get('active') or 'none'}) "
            f"stays active and {label} is blocked. Nothing was promoted."
            if not result.get("passed")
            else f"Self-test passed; the old model ({result.get('active') or 'none'}) "
            "stays active until promote."
        ),
    }
    return result


def promote(workspace: str | Path) -> Dict[str, Any]:
    """Make the staged model the default, only after a passed self-test."""

    state = load_state(workspace)
    pending = state.get("pending")
    if not isinstance(pending, dict) or not pending.get("model_key"):
        raise UpgradeError("no model is staged; nothing to promote")
    key = str(pending["model_key"])
    test = pending.get("self_test")
    if not isinstance(test, dict) or not test.get("passed"):
        raise UpgradeError(
            f"{pending.get('label') or key} has not passed its self-test on this hardware; "
            "the default was not changed"
        )
    old = state.get("active")
    state["rollback_target"] = old
    state["active"] = key
    installed = state.setdefault("installed", {})
    if isinstance(old, str) and old in installed:
        installed[old]["kept_for_rollback"] = True
    state["pending"] = None
    state["failure_streak"] = 0
    _record(state, "promote", key, f"new default; {old or 'none'} kept for one-tap rollback")
    save_state(workspace, state)
    label = pending.get("label") or BY_KEY.get(key, {}).get("label") or key
    return {
        "active": key,
        "label": label,
        "rollback_target": old,
        "kept_model": old,
        "plain": [
            f"{label} passed the self-test and is now the default model.",
            f"One-tap rollback: 'offgrid upgrade rollback' returns to {old or 'none'}."
            if old
            else "There was no old model to keep.",
            "If it misbehaves, OffGrid reverts automatically.",
        ],
    }


def rollback(workspace: str | Path) -> Dict[str, Any]:
    """One-tap rollback to the model that was active before the upgrade."""

    state = load_state(workspace)
    target = state.get("rollback_target")
    if not isinstance(target, str) or not target:
        raise UpgradeError("no rollback target: no upgrade has been promoted")
    current = state.get("active")
    state["active"] = target
    state["rollback_target"] = None
    state["pending"] = None
    state["failure_streak"] = 0
    _record(state, "rollback", target, f"rolled back from {current}")
    save_state(workspace, state)
    return {
        "active": target,
        "label": BY_KEY.get(target, {}).get("label") or target,
        "rolled_back_from": current,
        "plain": [
            f"Rolled back to {BY_KEY.get(target, {}).get('label') or target}.",
            f"{current or 'The new model'} stays installed, but is not the default.",
        ],
    }


def report_misbehavior(
    workspace: str | Path,
    reason: str = "",
    *,
    kind: str = "error",
    threshold: int = DEFAULT_ERROR_THRESHOLD,
) -> Dict[str, Any]:
    """Record bad behaviour of the active upgraded model and auto-revert."""

    state = load_state(workspace)
    active = state.get("active")
    target = state.get("rollback_target")
    kind_name = str(kind or "error").strip().lower()
    text = str(reason or kind_name).strip()
    if not isinstance(target, str) or not target or not isinstance(active, str) or not active:
        return {
            "reverted": False,
            "active": active,
            "reason": "no promoted upgrade is active, so there is nothing to revert",
            "plain": ["No upgrade is active. The current model stays as it is."],
        }
    streak = int(state.get("failure_streak") or 0) + 1
    if kind_name in IMMEDIATE_REVERT_KINDS or streak >= max(1, int(threshold)):
        state["active"] = target
        state["rollback_target"] = None
        state["pending"] = None
        state["failure_streak"] = 0
        state.setdefault("blocked", {})[active] = f"auto-reverted: {text}"
        _record(state, "auto-revert", target, f"from {active}: {text}")
        save_state(workspace, state)
        label = BY_KEY.get(target, {}).get("label") or target
        return {
            "reverted": True,
            "active": target,
            "label": label,
            "rolled_back_from": active,
            "reason": text,
            "plain": [
                f"{active} misbehaved ({text}). OffGrid reverted automatically to {label}.",
                f"{active} stays installed but is blocked from being offered again.",
            ],
        }
    state["failure_streak"] = streak
    _record(state, "misbehavior", active, f"({streak}/{max(1, int(threshold))}) {text}")
    save_state(workspace, state)
    return {
        "reverted": False,
        "active": active,
        "failure_streak": streak,
        "threshold": max(1, int(threshold)),
        "reason": text,
        "plain": [
            f"Recorded one problem with {active} ({streak}/{max(1, int(threshold))}): {text}.",
            "It will revert automatically if this repeats.",
        ],
    }


def retry(workspace: str | Path, model_key: str) -> Dict[str, Any]:
    """Clear a blocked/failed model so it can be offered or staged again."""

    key = str(model_key or "").strip().lower()
    state = load_state(workspace)
    blocked = state.setdefault("blocked", {})
    if key not in blocked:
        raise UpgradeError(f"{key} is not blocked")
    del blocked[key]
    _record(state, "retry", key, "cleared block")
    save_state(workspace, state)
    return {"cleared": key, "plain": [f"{key} can be offered or staged again."]}


def status(workspace: str | Path) -> Dict[str, Any]:
    """Return the upgrade state with plain-word lines for the terminal."""

    state = load_state(workspace)
    active = state.get("active")
    lines: List[str] = []
    if active:
        lines.append(
            f"Active model: {BY_KEY.get(active, {}).get('label') or active}"
            + (f" (was: {state.get('rollback_target')})" if state.get("rollback_target") else "")
        )
    else:
        lines.append("Active model: not set by an upgrade yet (the setup default is used).")
    pending = state.get("pending")
    if isinstance(pending, dict) and pending.get("model_key"):
        test = pending.get("self_test")
        if isinstance(test, dict):
            verdict = "passed" if test.get("passed") else "failed: " + ", ".join(test.get("failed") or [])
            lines.append(f"Staged: {pending.get('label') or pending['model_key']} (self-test {verdict})")
        else:
            lines.append(f"Staged: {pending.get('label') or pending['model_key']} (self-test not run yet)")
    for key, reason in sorted((state.get("blocked") or {}).items()):
        lines.append(f"Blocked: {key} ({reason})")
    installed = state.get("installed") or {}
    if installed:
        lines.append("Installed: " + ", ".join(sorted(installed)) + " (old models are kept for rollback)")
    lines.append("Upgrades are offered, never forced. A new model becomes default only after it passes the self-test.")
    return {
        "active": active,
        "rollback_target": state.get("rollback_target"),
        "pending": pending,
        "installed": installed,
        "blocked": state.get("blocked") or {},
        "failure_streak": state.get("failure_streak") or 0,
        "history": state.get("history") or [],
        "plain": lines,
    }
