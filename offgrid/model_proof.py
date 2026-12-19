"""Real model smoke test and fit card for the OffGrid Command Center.

A fake-runner test proves the code path, not the laptop.  This module runs one
real proof when the caller allows it: provision only with explicit permission,
start the pinned local model, send one short prompt, measure time and observed
memory, then save a private fit card at
``.offgrid/command-center/model-proof.json``.

Failures are saved honestly with ``ok: False``.  A missing model, a refused
download, a failed start and an empty reply are never reported as success.
"""

from __future__ import annotations

import json
import math
import platform
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .embedded_runtime import DEFAULT_MODEL_KEY
from .path_safety import is_link_like
from .private import write_private_text
from .resource_guard import (
    directory_usage_gb,
    fit_estimate,
    free_disk_gb,
    process_rss_bytes,
)

SCHEMA_VERSION = 1
FIT_CARD_FILENAME = "model-proof.json"
DEFAULT_PROMPT = "Reply with the single word: ready."
MAX_PROMPT_CHARS = 500
MAX_REPLY_PREVIEW = 360
GIB = 1024 ** 3

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+\S+|(?:token|secret|password|passwd|api[_-]?key|access[_-]?key)"
    r"\s*[:=]\s*['\"]?[^\s'\",;]+)"
)


def _safe_text(value: Any, limit: int = 300) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    text = _SECRET_RE.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _iso(clock: Callable[[], float]) -> str:
    try:
        stamp = float(clock())
    except Exception:
        stamp = time.time()
    if not math.isfinite(stamp) or stamp <= 0:
        stamp = time.time()
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _round_gb(value: Any, digits: int = 4) -> Optional[float]:
    number = _number(value)
    if number is None or number < 0:
        return None
    return round(number, digits)


def _extract_reply_text(result: Any) -> str:
    """Read text from a Completion, a dict, a string, or a provider object."""
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            message = first.get("message") if isinstance(first, dict) else None
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
        for key in ("content", "text", "reply"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    for attr in ("text", "content"):
        value = getattr(result, attr, None)
        if isinstance(value, str):
            return value
    return ""


def _card_path_for(runtime: Any, card_path: Any = None) -> Path:
    if card_path is not None:
        return Path(card_path).expanduser()
    state_dir = getattr(runtime, "state_dir", None)
    if state_dir is not None:
        return Path(state_dir) / FIT_CARD_FILENAME
    root = getattr(runtime, "root", None)
    if root is not None:
        return Path(root) / ".offgrid" / "command-center" / FIT_CARD_FILENAME
    return Path(".offgrid") / "command-center" / FIT_CARD_FILENAME


def fit_card_path(target: Any) -> Path:
    """Return the fit-card path for a runtime, workspace root, or direct path."""
    if isinstance(target, (str, Path)):
        path = Path(target).expanduser()
        if path.suffix.lower() == ".json":
            return path
        return path / ".offgrid" / "command-center" / FIT_CARD_FILENAME
    return _card_path_for(target)


def load_fit_card(target: Any) -> Optional[Dict[str, Any]]:
    """Read the saved fit card, or return ``None`` when absent or damaged."""
    path = fit_card_path(target)
    try:
        if is_link_like(path) or not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(raw, dict):
        return None
    return raw


def fit_card_summary(card: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Keep only the fields a Control Center card needs."""
    if not isinstance(card, dict):
        return None
    fit = card.get("fit") if isinstance(card.get("fit"), dict) else {}
    elapsed = card.get("elapsed_seconds") if isinstance(card.get("elapsed_seconds"), dict) else {}
    advice = fit.get("advice") if isinstance(fit.get("advice"), list) else []
    next_steps = card.get("next_steps") if isinstance(card.get("next_steps"), list) else []
    return {
        "ok": bool(card.get("ok")),
        "reason": str(card.get("reason") or ""),
        "verdict": str(fit.get("verdict") or "unverified"),
        "label": str(fit.get("label") or ""),
        "headline": str(fit.get("headline") or ""),
        "model_key": str(card.get("model_key") or ""),
        "model_label": str(card.get("model_label") or ""),
        "generated_at": str(card.get("generated_at") or ""),
        "answered_seconds": elapsed.get("chat"),
        "observed_rss_gb": fit.get("observed_rss_gb"),
        "recommended_ram_gb": fit.get("recommended_ram_gb"),
        "ram_limit_gb": fit.get("ram_limit_gb"),
        "advice": [str(item) for item in advice[:3]],
        "next_steps": [str(item) for item in next_steps[:3]],
        "card_path": str(card.get("card_path") or ""),
        "saved": bool(card.get("saved", True)),
    }


def _spec_for(status: Dict[str, Any], key: str) -> Dict[str, Any]:
    models = status.get("models")
    if not isinstance(models, list):
        return {}
    for item in models:
        if not isinstance(item, dict):
            continue
        if key and str(item.get("key") or "") == key:
            return item
    return {}


def _limits_from_status(status: Dict[str, Any]) -> Dict[str, Any]:
    limits = status.get("limits")
    if isinstance(limits, dict):
        return limits
    effective = status.get("effective_limits")
    return effective if isinstance(effective, dict) else {}


def _guard_metrics(runtime: Any) -> Dict[str, Any]:
    try:
        status = runtime.status()
    except Exception:
        return {}
    if not isinstance(status, dict):
        return {}
    guard = status.get("guard")
    if not isinstance(guard, dict):
        return {}
    metrics = guard.get("metrics")
    return metrics if isinstance(metrics, dict) else {}


def _observe_resources(
    runtime: Any,
    *,
    rss_sampler: Optional[Callable[[Any], Optional[int]]],
    free_disk_sampler: Optional[Callable[[], Optional[float]]],
    disk_used_sampler: Optional[Callable[[], Optional[float]]],
) -> Dict[str, Any]:
    """Take a fresh best-effort sample without changing the model state."""
    snapshot: Dict[str, Any] = {
        "process_rss_gb": None,
        "free_disk_gb": None,
        "disk_used_gb": None,
        "battery_percent": None,
        "thermal_c": None,
    }
    metrics = _guard_metrics(runtime)
    for key in ("battery_percent", "thermal_c"):
        value = _number(metrics.get(key))
        if value is not None:
            snapshot[key] = round(value, 1)

    pid: Any = None
    try:
        child = getattr(runtime, "_child", None)
        pid = getattr(child, "pid", None)
    except Exception:
        pid = None
    sampler = rss_sampler or process_rss_bytes
    rss_gb: Optional[float] = None
    try:
        if pid is not None:
            raw = sampler(pid)
            if raw is not None:
                number = _number(raw)
                if number is not None and number >= 0:
                    rss_gb = number / GIB
    except Exception:
        rss_gb = None
    if rss_gb is None:
        rss_gb = _number(metrics.get("process_rss_gb"))
    snapshot["process_rss_gb"] = _round_gb(rss_gb, 4)

    free_gb: Optional[float] = None
    try:
        if free_disk_sampler is not None:
            free_gb = _number(free_disk_sampler())
        elif _number(metrics.get("free_disk_gb")) is not None:
            free_gb = _number(metrics.get("free_disk_gb"))
        else:
            anchor = getattr(runtime, "_disk_anchor", None)
            if callable(anchor):
                free_gb = free_disk_gb(anchor())
            else:
                root = getattr(runtime, "root", None)
                if root is not None:
                    free_gb = free_disk_gb(root)
    except Exception:
        free_gb = None
    if free_gb is not None and free_gb < 0:
        free_gb = None
    snapshot["free_disk_gb"] = _round_gb(free_gb, 3)

    used_gb: Optional[float] = None
    try:
        if disk_used_sampler is not None:
            used_gb = _number(disk_used_sampler())
        elif _number(metrics.get("disk_used_gb")) is not None:
            used_gb = _number(metrics.get("disk_used_gb"))
        else:
            roots_fn = getattr(runtime, "_guard_roots", None)
            if callable(roots_fn):
                used_gb = directory_usage_gb(roots_fn())
            else:
                state_dir = getattr(runtime, "state_dir", None)
                if state_dir is not None:
                    used_gb = directory_usage_gb([state_dir])
    except Exception:
        used_gb = None
    if used_gb is not None and used_gb < 0:
        used_gb = None
    snapshot["disk_used_gb"] = _round_gb(used_gb, 3)
    return snapshot


def _advice_for(
    *,
    ok: bool,
    reason: str,
    fit_status: str,
    ram_limit: Optional[float],
    observed: Optional[float],
    required: Optional[float],
) -> List[str]:
    advice: List[str] = []
    if reason == "permission_required":
        return [
            "Nothing was downloaded or started.",
            "Allow the one-time pinned model download in System & Model, then run the proof again.",
        ]
    if reason == "invalid_model":
        return ["Choose one of the models listed in System & Model and run the proof again."]
    if reason == "model_busy":
        return ["Stop the running local model first, then test the other model."]
    if reason == "provisioning_failed":
        return [
            "Check the network connection, free disk space and the pinned file list.",
            "Try the proof again after the download can finish.",
        ]
    if reason == "start_failed":
        return [
            "Check the model log in System & Model. The runtime or its files may be incomplete.",
            "Try a smaller model, or raise the memory limit only if this laptop has enough free memory.",
        ]
    if reason in ("chat_failed", "empty_reply"):
        return [
            "The model started but did not give a usable answer.",
            "Check the model log and close memory-heavy apps, then run the proof again.",
        ]
    if not ok:
        return ["Read the error above, fix the cause, then run the proof again."]

    if fit_status == "does_not_fit":
        advice.append(
            "Choose a smaller model, or raise the RAM limit only if the laptop has enough free memory."
        )
    elif fit_status == "tight":
        advice.append("Close other apps before using the model, or choose a smaller model for more room.")
    else:
        if ram_limit is not None:
            advice.append("The model stayed within the saved RAM limit.")
        else:
            advice.append("No RAM limit is set. A limit helps protect the laptop from memory pressure.")
    if observed is not None and required is not None and observed > required:
        advice.append(
            f"The model used {observed:g} GB at run time; plan for about {max(observed, required):g} GB or more."
        )
    advice.append("Run the proof again after changing the model or the system limits.")
    return advice


def run_model_proof(
    runtime: Any,
    *,
    model_key: Optional[str] = None,
    allow_download: bool = False,
    prompt: str = DEFAULT_PROMPT,
    start_timeout: float = 30.0,
    card_path: Any = None,
    now: Optional[Callable[[], float]] = None,
    monotonic: Optional[Callable[[], float]] = None,
    rss_sampler: Optional[Callable[[Any], Optional[int]]] = None,
    free_disk_sampler: Optional[Callable[[], Optional[float]]] = None,
    disk_used_sampler: Optional[Callable[[], Optional[float]]] = None,
) -> Dict[str, Any]:
    """Run one real model proof and save a private fit card.

    The runtime is provisioned only when ``allow_download`` is true.  If files
    are missing and downloads are not allowed, the result is an honest
    ``permission_required`` card with no download and no process start.
    If the proof started the model itself, it stops it again afterwards unless
    the profile turns on-demand loading off.
    """
    text_prompt = _safe_text(prompt, MAX_PROMPT_CHARS)
    if not text_prompt:
        raise ValueError("the proof prompt cannot be empty")
    if len(str(prompt or "").strip()) > MAX_PROMPT_CHARS:
        raise ValueError(f"the proof prompt is too long (maximum {MAX_PROMPT_CHARS} characters)")
    now_fn = now or time.time
    mono_fn = monotonic or time.monotonic

    def clock_value() -> float:
        try:
            value = float(mono_fn())
            return value if math.isfinite(value) else 0.0
        except Exception:
            return 0.0

    requested_key = str(model_key or "").strip().lower()
    card: Dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "generated_at": _iso(now_fn),
        "ok": False,
        "reason": "",
        "message": "",
        "model_key": requested_key,
        "model_label": "",
        "model": "",
        "prompt": text_prompt,
        "reply_preview": "",
        "elapsed_seconds": {
            "provision": None,
            "start": None,
            "chat": None,
            "total": None,
        },
        "memory": {
            "observed_rss_gb": None,
            "peak_rss_gb": None,
            "catalog_required_ram_gb": None,
            "ram_limit_gb": None,
        },
        "disk": {
            "free_disk_gb": None,
            "used_disk_gb": None,
            "disk_limit_gb": None,
            "model_gb": None,
        },
        "limits": {},
        "runtime_state_before": "",
        "runtime_state_after": "",
        "stopped_after_proof": False,
        "fit": {
            "verdict": "unverified",
            "label": "Not checked yet",
            "fits_limits": None,
            "headline": "The model proof has not finished yet.",
            "observed_rss_gb": None,
            "recommended_ram_gb": None,
            "ram_limit_gb": None,
            "advice": [],
        },
        "next_steps": [],
        "hardware": {
            "platform": f"{platform.system()}-{platform.machine()}",
        },
        "error": "",
        "card_path": str(_card_path_for(runtime, card_path)),
    }
    started = clock_value()
    observations: List[Dict[str, Any]] = []
    reason = ""
    message = ""
    error_text = ""
    started_by_proof = False
    preserve_running = False
    key = requested_key
    status: Dict[str, Any] = {}
    provision_seconds: Optional[float] = None
    start_seconds: Optional[float] = None
    chat_seconds: Optional[float] = None
    reply_text = ""

    def mark(mono_start: Optional[float]) -> Optional[float]:
        if mono_start is None:
            return None
        value = clock_value() - mono_start
        return round(max(0.0, value), 3)

    try:
        initial = runtime.status()
        if not isinstance(initial, dict):
            raise RuntimeError("the runtime status was not readable")
        status = initial
        was_running = status.get("state") == "running"
        preserve_running = bool(was_running or status.get("on_demand") is False)
        current_key = str(status.get("model_key") or "").strip().lower()
        if requested_key and requested_key != current_key:
            select = getattr(runtime, "select_model", None)
            if callable(select):
                if was_running:
                    reason = "model_busy"
                    message = "Stop the running local model before testing another model."
                    raise _ProofStop()
                try:
                    selected = select(requested_key)
                except Exception as exc:
                    reason = "invalid_model"
                    message = _safe_text(exc, 300) or "the model could not be selected"
                    raise _ProofStop()
                if isinstance(selected, dict):
                    status = selected
                else:
                    status = runtime.status()
                current_key = str(status.get("model_key") or requested_key).strip().lower()
            else:
                reason = "invalid_model"
                message = "This runtime cannot switch to the requested model."
                raise _ProofStop()
        key = current_key or requested_key

        if bool(status.get("needs_provision")):
            if not allow_download:
                reason = "permission_required"
                message = (
                    "The pinned model or runtime is not installed. Explicit permission "
                    "is required before any download; nothing was downloaded or started."
                )
                raise _ProofStop()
            prov_key = key or requested_key or DEFAULT_MODEL_KEY
            provision_start = clock_value()
            try:
                provisioned = runtime.provision(prov_key, allow_download=True)
                if isinstance(provisioned, dict):
                    status = provisioned
                else:
                    status = runtime.status()
            except Exception as exc:
                reason = "provisioning_failed"
                message = _safe_text(exc, 300) or "the pinned model could not be provisioned"
                card["error"] = message
                raise _ProofStop()
            provision_seconds = mark(provision_start)
            if not isinstance(status, dict) or not status:
                status = runtime.status()
            key = str(status.get("model_key") or prov_key).strip().lower()

        card["runtime_state_before"] = str(status.get("state") or "")
        limits = _limits_from_status(status)
        card["limits"] = {
            "ram_limit_gb": _number(limits.get("ram_limit_gb")),
            "disk_limit_gb": _number(limits.get("disk_limit_gb")),
            "model_gb_max": _number(limits.get("model_gb_max")),
            "cpu_threads": limits.get("cpu_threads"),
        }
        spec = _spec_for(status, key)
        model_label = str(spec.get("label") or status.get("model_label") or status.get("model") or "")
        card["model_key"] = key
        card["model_label"] = _safe_text(model_label, 120)
        card["model"] = _safe_text(status.get("model") or spec.get("file") or "", 160)
        required_ram = _number(spec.get("ram_gb"))
        model_gb = _number(spec.get("gb"))
        card["memory"]["catalog_required_ram_gb"] = _round_gb(required_ram, 2)
        card["memory"]["ram_limit_gb"] = _number(limits.get("ram_limit_gb"))
        card["disk"]["disk_limit_gb"] = _number(limits.get("disk_limit_gb"))
        card["disk"]["model_gb"] = _round_gb(model_gb, 3)

        running = status
        if status.get("state") != "running":
            start_mark = clock_value()
            try:
                started_status = runtime.start(wait_seconds=float(start_timeout or 30.0))
                started_by_proof = True
            except Exception as exc:
                reason = "start_failed"
                message = _safe_text(exc, 300) or "the local model could not start"
                card["error"] = message
                raise _ProofStop()
            start_seconds = mark(start_mark)
            running = started_status if isinstance(started_status, dict) else runtime.status()
        else:
            start_seconds = 0.0
        limits = _limits_from_status(running) or limits
        card["limits"] = {
            "ram_limit_gb": _number(limits.get("ram_limit_gb")),
            "disk_limit_gb": _number(limits.get("disk_limit_gb")),
            "model_gb_max": _number(limits.get("model_gb_max")),
            "cpu_threads": limits.get("cpu_threads"),
        }
        spec = _spec_for(running, key) or spec
        if spec:
            card["model_label"] = _safe_text(
                str(spec.get("label") or card["model_label"] or ""), 120
            )
            card["model"] = _safe_text(
                str(card["model"] or spec.get("file") or ""), 160
            )
            required_ram = _number(spec.get("ram_gb"))
            model_gb = _number(spec.get("gb"))
            card["memory"]["catalog_required_ram_gb"] = _round_gb(required_ram, 2)
            card["disk"]["model_gb"] = _round_gb(model_gb, 3)
        observations.append(
            _observe_resources(
                runtime,
                rss_sampler=rss_sampler,
                free_disk_sampler=free_disk_sampler,
                disk_used_sampler=disk_used_sampler,
            )
        )

        chat_mark = clock_value()
        try:
            reply = runtime.chat([_prompt_message(text_prompt)])
        except Exception as exc:
            reason = "chat_failed"
            message = _safe_text(exc, 300) or "the local model chat request failed"
            card["error"] = message
            raise _ProofStop()
        chat_seconds = mark(chat_mark)
        reply_text = _extract_reply_text(reply).strip()
        if not reply_text:
            reason = "empty_reply"
            message = "The local model returned no text."
            card["error"] = message
            raise _ProofStop()
        observations.append(
            _observe_resources(
                runtime,
                rss_sampler=rss_sampler,
                free_disk_sampler=free_disk_sampler,
                disk_used_sampler=disk_used_sampler,
            )
        )
        card["reply_preview"] = _safe_text(reply_text, MAX_REPLY_PREVIEW)
        reason = "passed"
        message = "The local model answered the test prompt."
    except _ProofStop:
        # Expected, honestly reported proof failures; sampling below still
        # records what was observed before the failure.
        observations.append(
            _observe_resources(
                runtime,
                rss_sampler=rss_sampler,
                free_disk_sampler=free_disk_sampler,
                disk_used_sampler=disk_used_sampler,
            )
        )
    except Exception as exc:  # noqa: BLE001 - a proof must report any failure
        reason = "unexpected_error"
        error_text = _safe_text(exc, 300) or exc.__class__.__name__
        message = "The model proof could not complete: " + error_text
        card["error"] = error_text
    finally:
        # Stop a model that this proof started, unless on-demand loading is
        # off or the user already had it running.
        if started_by_proof and not preserve_running:
            try:
                runtime.stop()
                card["stopped_after_proof"] = True
            except Exception as exc:
                note = _safe_text(exc, 160)
                if note:
                    card["stop_note"] = note
        try:
            final_status = runtime.status()
            if isinstance(final_status, dict):
                card["runtime_state_after"] = str(final_status.get("state") or "")
        except Exception:
            pass
        card["elapsed_seconds"] = {
            "provision": provision_seconds,
            "start": start_seconds,
            "chat": chat_seconds,
            "total": mark(started),
        }

    # Choose the largest observed memory value as the peak for the fit card.
    rss_values = [
        _number(item.get("process_rss_gb"))
        for item in observations
        if isinstance(item, dict) and _number(item.get("process_rss_gb")) is not None
    ]
    observed_rss = max(rss_values) if rss_values else None
    free_values = [
        _number(item.get("free_disk_gb"))
        for item in observations
        if isinstance(item, dict) and _number(item.get("free_disk_gb")) is not None
    ]
    used_values = [
        _number(item.get("disk_used_gb"))
        for item in observations
        if isinstance(item, dict) and _number(item.get("disk_used_gb")) is not None
    ]
    latest = observations[-1] if observations else {}
    free_disk = free_values[-1] if free_values else None
    used_disk = max(used_values) if used_values else None
    limits = card.get("limits") if isinstance(card.get("limits"), dict) else {}
    ram_limit = _number(limits.get("ram_limit_gb"))
    disk_limit = _number(limits.get("disk_limit_gb"))
    if observed_rss is None:
        # The runtime guard may have sampled just before stop.
        metrics = _guard_metrics(runtime)
        observed_rss = _number(metrics.get("process_rss_gb"))
        free_disk = free_disk if free_disk is not None else _number(metrics.get("free_disk_gb"))
        used_disk = used_disk if used_disk is not None else _number(metrics.get("disk_used_gb"))
    card["memory"]["observed_rss_gb"] = _round_gb(observed_rss, 4)
    card["memory"]["peak_rss_gb"] = _round_gb(observed_rss, 4)
    card["memory"]["ram_limit_gb"] = ram_limit
    card["disk"]["free_disk_gb"] = _round_gb(free_disk, 3)
    card["disk"]["used_disk_gb"] = _round_gb(used_disk, 3)
    card["disk"]["disk_limit_gb"] = disk_limit
    if isinstance(latest, dict):
        card["hardware"]["battery_percent"] = latest.get("battery_percent")
        card["hardware"]["thermal_c"] = latest.get("thermal_c")

    spec = _spec_for(status, key)
    model_gb = _number(card["disk"].get("model_gb"))
    required_ram = _number(card["memory"].get("catalog_required_ram_gb"))
    fit = fit_estimate(
        model_gb=model_gb or 0.0,
        required_ram_gb=required_ram or 0.0,
        observed_rss_gb=observed_rss,
        ram_limit_gb=ram_limit,
    )
    ok = reason == "passed"
    if ok:
        if fit["fits_limits"] is False or fit["verdict"] == "does_not_fit":
            verdict = "does_not_fit"
            label = "Too close to the RAM limit"
            headline = "The model answered, but it used more memory than the saved limit."
        elif fit["verdict"] == "tight":
            verdict = "tight"
            label = "Fits, with little room"
            headline = "The model works on this laptop, but memory use is close to the saved limit."
        else:
            verdict = "good"
            label = "Fits this laptop"
            headline = "The model works on this laptop and answered the test prompt."
    elif reason == "permission_required":
        verdict = "unverified"
        label = "Not checked yet"
        headline = "The model is not installed yet. Allow one download to run the proof."
    else:
        verdict = "not_proven"
        label = "Proof did not finish"
        headline = "The model did not pass the proof on this laptop."
    advice = _advice_for(
        ok=ok,
        reason=reason,
        fit_status=verdict,
        ram_limit=ram_limit,
        observed=observed_rss,
        required=required_ram,
    )
    card["ok"] = ok
    card["reason"] = reason or "unexpected_error"
    card["message"] = message or error_text
    card["error"] = card.get("error") or ("" if ok else (message or error_text))
    card["fit"] = {
        "verdict": verdict,
        "label": label,
        "fits_limits": bool(fit["fits_limits"]) if ok else None,
        "headline": headline,
        "observed_rss_gb": card["memory"]["observed_rss_gb"],
        "recommended_ram_gb": fit["recommended_ram_gb"],
        "ram_limit_gb": ram_limit,
        "required_ram_gb": required_ram,
        "headroom": fit["headroom"],
        "reasons": list(fit["reasons"]),
        "advice": advice,
    }
    if ok:
        next_steps = []
        if verdict == "tight":
            next_steps.append("Close other apps before starting the model.")
        if verdict == "does_not_fit":
            next_steps.append("Pick a smaller model or raise the limit only if memory is free.")
        next_steps.append("Use the model in Learn or Coding, or run the proof again later.")
        card["next_steps"] = next_steps
    else:
        card["next_steps"] = list(advice[:3])

    target = _card_path_for(runtime, card_path)
    card["card_path"] = str(target)
    try:
        write_private_text(
            target,
            json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
        card["saved"] = True
    except OSError as exc:
        card["saved"] = False
        card["save_error"] = _safe_text(exc, 200)
    return card


class _ProofStop(Exception):
    """Internal control flow for an expected proof failure."""


def _prompt_message(text: str) -> Any:
    """Use the shared Message type when available; plain dicts are fine too."""
    try:
        from .models import Message

        return Message(role="user", content=text)
    except Exception:
        return {"role": "user", "content": text}
