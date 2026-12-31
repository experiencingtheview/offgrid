"""Offline translation for OffGrid with verified-language rules.

OffGrid translates English and Spanish text with a local model only.  It does
not call a cloud service, does not use an account and keeps no telemetry.

Language claims are gated by proof.  A language is marked ``verified`` only
when a saved proof card for the current device passes all of these checks:

- model size: the model file is not larger than the language limit;
- speed: the average time for the short spot-check phrases is within limit;
- accuracy: every English-to-Spanish and Spanish-to-English spot-check passes
  its required keyword checks.

Without a passing proof for this device the language stays ``unverified`` and
the UI shows a draft warning.  The proof is only a spot-check, not a guarantee
for every sentence.  Mesh text uses a small byte budget so a message can fit a
short radio text channel; OffGrid does not send radio traffic itself.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import re
import secrets
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .models import Message
from .path_safety import is_link_like
from .private import write_private_text

SCHEMA_VERSION = 1
SPOT_CHECK_SUITE_VERSION = 1
PROOF_DIR_NAME = "translation-proofs"
MAX_INPUT_CHARS = 1200
MAX_OUTPUT_CHARS = 2400
MESH_MAX_BYTES = 200
MAX_MESH_BYTES = MESH_MAX_BYTES
DEFAULT_TARGET = "es"
ROADMAP_NOTE = (
    "Roadmap: this item is not verified on phone hardware yet. "
    "Do not treat it as a working phone feature until a saved proof passes there."
)
SPANISH_VOICE_ROADMAP_NOTE = (
    "Roadmap: the optional Spanish reply voice has not been heard or timed on a phone. "
    "It is not a verified phone feature yet."
)
VOICE_TO_VOICE_ROADMAP_NOTE = (
    "Roadmap: voice-to-voice translation through the phone hub is wired, but speech "
    "accuracy and end-to-end latency have not been verified on phone hardware."
)
UI_ROADMAP_NOTE = (
    "Roadmap: Spanish interface text covers the core sign-in, loading, Studio shell, "
    "translation and voice panels, Phone Field, Phone Home, AR Field, Command Center "
    "shell, first-run setup and emergency phrasebook. Long help text, deep tool "
    "panels, diagnostics dialogs and live server messages can stay in English until "
    "they are translated and reviewed."
)

LANGUAGES: Dict[str, Dict[str, str]] = {
    "en": {"code": "en", "name": "English", "native_name": "English"},
    "es": {"code": "es", "name": "Spanish", "native_name": "Español"},
}

# Only English and Spanish are offered in this round.  Do not add a language
# here without spot-checks, a model limit and a device proof path.
LANGUAGE_CARDS: Dict[str, Dict[str, Any]] = {
    "es": {
        "code": "es",
        "name": "Spanish",
        "native_name": "Español",
        "pairs": (("en", "es"), ("es", "en")),
        "max_model_gb": 2.5,
        "max_avg_seconds": 8.0,
        "min_accuracy": 1.0,
        "suite_version": SPOT_CHECK_SUITE_VERSION,
        "model_note": (
            "Use a local multilingual model that fits the phone or computer. "
            "The proof records the real model name, size, speed and accuracy."
        ),
    }
}

# Each group must match at least one alternative in the normalized output.
SPOT_CHECKS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "en-es-hospital",
        "source": "en",
        "target": "es",
        "text": "Where is the nearest hospital?",
        "groups": (("hospital",), ("donde", "cerca", "cercano", "mas cercano")),
    },
    {
        "id": "en-es-water",
        "source": "en",
        "target": "es",
        "text": "I need drinking water.",
        "groups": (("agua",), ("necesito", "quiero")),
    },
    {
        "id": "en-es-ambulance",
        "source": "en",
        "target": "es",
        "text": "Call an ambulance.",
        "groups": (("ambulancia",), ("llame", "llama", "llamar")),
    },
    {
        "id": "en-es-no-enter",
        "source": "en",
        "target": "es",
        "text": "Do not enter. The building is not safe.",
        "groups": (("no entre", "no entrar", "no pase"), ("seguro", "segura")),
    },
    {
        "id": "es-en-help",
        "source": "es",
        "target": "en",
        "text": "Necesito ayuda.",
        "groups": (("need", "want"), ("help",)),
    },
    {
        "id": "es-en-water",
        "source": "es",
        "target": "en",
        "text": "¿Dónde está el agua potable?",
        "groups": (("where",), ("drinking water", "potable water", "water")),
    },
    {
        "id": "es-en-emergency",
        "source": "es",
        "target": "en",
        "text": "Llame a los servicios de emergencia.",
        "groups": (("call",), ("emergency",)),
    },
    {
        "id": "es-en-fire",
        "source": "es",
        "target": "en",
        "text": "El fuego no está controlado.",
        "groups": (("fire",), ("not", "uncontrolled", "out of control")),
    },
)

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+\S+|(?:token|secret|password|passwd|api[_-]?key|access[_-]?key)"
    r"\s*[:=]\s*['\"]?[^\s'\",;]+)"
)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_PREFIX_RE = re.compile(
    r"(?i)^\s*(?:translation|translated text|spanish|english|español|espanol|inglés|ingles)\s*[:：-]\s*"
)
_QUOTES = "\"'“”‘’«»"


class TranslationError(ValueError):
    """A translation input, output, language or proof is not acceptable."""


def host_platform() -> str:
    """Return a short platform label; Termux is marked as the phone target."""
    prefix = str(os.environ.get("PREFIX") or "")
    termux = bool(os.environ.get("TERMUX_VERSION")) or ".termux" in prefix or "com.termux" in prefix
    machine = platform.machine().lower() or "unknown"
    if termux:
        return f"android-termux-{machine}"
    system = (platform.system() or "unknown").lower()
    return f"{system}-{machine}"


def _safe_text(value: Any, limit: int = 300) -> str:
    text = " ".join(str(value or "").split())
    text = _SECRET_RE.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text).casefold()
    return " ".join(text.split())


def _has_term(normalized_output: str, alternatives: Sequence[str]) -> bool:
    for alternative in alternatives:
        folded = _fold(alternative)
        if not folded:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(folded) + r"(?![a-z0-9])", normalized_output):
            return True
    return False


def pair_language(source: str, target: str) -> str:
    """Return the non-English language card code for a supported pair."""
    src = str(source or "").strip().lower()
    dst = str(target or "").strip().lower()
    if src not in LANGUAGES or dst not in LANGUAGES:
        raise TranslationError("only English and Spanish are available in this round")
    if src == dst:
        raise TranslationError("choose two different languages")
    if "es" not in (src, dst):
        raise TranslationError("only English and Spanish pairs are available in this round")
    return "es"


def _clean_input(text: Any, *, limit: int = MAX_INPUT_CHARS) -> str:
    if not isinstance(text, str):
        raise TranslationError("text must be a string")
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32 and ord(ch) != 127)
    if not cleaned:
        raise TranslationError("there is no text to translate")
    if len(cleaned) > limit:
        raise TranslationError(f"text is too long (maximum {limit} characters)")
    return cleaned


def clean_translation_output(value: Any, *, source_text: str = "") -> str:
    """Turn one raw model reply into a short, plain translation line."""
    if not isinstance(value, str):
        raise TranslationError("the model returned no text")
    text = value.strip()
    if not text:
        raise TranslationError("the model returned no text")
    text = _FENCE_RE.sub("", text).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = lines[0] if lines else ""
    text = _PREFIX_RE.sub("", text).strip()
    while len(text) >= 2 and text[0] in _QUOTES and text[-1] in _QUOTES:
        text = text[1:-1].strip()
    text = " ".join(text.split())
    if not text:
        raise TranslationError("the model returned no usable translation")
    if len(text) > MAX_OUTPUT_CHARS:
        raise TranslationError("the translation is too long")
    if source_text and text.casefold() == source_text.strip().casefold():
        # Same text in both languages can be valid for names, so only flag it
        # when the text contains letters beyond a short token.
        if len(text) > 24:
            raise TranslationError("the model returned the input unchanged")
    return text


def build_translation_messages(text: str, source: str, target: str) -> List[Message]:
    """Build the strict local-model prompt for one translation."""
    pair_language(source, target)
    src = LANGUAGES[source]["name"]
    dst = LANGUAGES[target]["name"]
    return [
        Message(
            "system",
            (
                "You are an offline translation engine. Translate the user's text "
                f"from {src} to {dst}. Reply with only the translation. Do not add "
                "notes, quotes, the original text, or explanations. Keep names, "
                "numbers and emergency meanings exact. If uncertain, translate "
                "plainly and do not invent details."
            ),
        ),
        Message("user", text),
    ]


def translate_with_provider(
    provider: Any,
    text: str,
    source: str = "en",
    target: str = DEFAULT_TARGET,
) -> str:
    """Translate with a local provider or runner that has ``chat(messages)``."""
    cleaned = _clean_input(text)
    messages = build_translation_messages(cleaned, source, target)
    try:
        completion = provider.chat(messages, temperature=0.0, max_tokens=320)
    except TypeError:
        completion = provider.chat(messages)
    raw = getattr(completion, "text", None)
    if raw is None and isinstance(completion, Mapping):
        raw = completion.get("text") or completion.get("content")
    if raw is None and isinstance(completion, str):
        raw = completion
    return clean_translation_output(raw, source_text=cleaned)


def make_translate_fn(provider: Any) -> Callable[[str, str, str], str]:
    """Return ``translate_fn(text, source, target)`` for a local provider."""

    def _fn(text: str, source: str, target: str) -> str:
        return translate_with_provider(provider, text, source, target)

    return _fn


def translate_text(
    translate_fn: Callable[[str, str, str], str],
    text: Any,
    *,
    source: str = "en",
    target: str = DEFAULT_TARGET,
    mode: str = "text",
) -> Dict[str, Any]:
    """Translate one short text and enforce the optional mesh byte budget."""
    lang = pair_language(source, target)
    src = str(source or "").strip().lower()
    dst = str(target or "").strip().lower()
    kind = str(mode or "text").strip().lower()
    if kind not in ("text", "mesh"):
        raise TranslationError("mode must be 'text' or 'mesh'")
    cleaned = _clean_input(text)
    if kind == "mesh":
        input_bytes = len(cleaned.encode("utf-8"))
        if input_bytes > MESH_MAX_BYTES:
            raise TranslationError(
                f"mesh message is too long ({input_bytes} bytes; maximum {MESH_MAX_BYTES} bytes)"
            )
    try:
        raw = translate_fn(cleaned, src, dst)
    except TranslationError:
        raise
    except Exception as exc:  # noqa: BLE001 - local model failures are reported plainly
        raise TranslationError("local translation failed: " + _safe_text(exc, 200)) from exc
    translated = clean_translation_output(raw, source_text=cleaned)
    encoded = translated.encode("utf-8")
    if kind == "mesh" and len(encoded) > MESH_MAX_BYTES:
        raise TranslationError(
            "the translated mesh message is too long "
            f"({len(encoded)} bytes; maximum {MESH_MAX_BYTES} bytes). "
            "Use shorter words and try again."
        )
    result: Dict[str, Any] = {
        "ok": True,
        "text": translated,
        "source": src,
        "target": dst,
        "language": lang,
        "mode": kind,
        "chars": len(translated),
        "bytes": len(encoded),
        "input_bytes": len(cleaned.encode("utf-8")),
    }
    if kind == "mesh":
        result["mesh_limit_bytes"] = MESH_MAX_BYTES
    return result


# ---------------------------------------------------------------------------
# Proof cards and language status
# ---------------------------------------------------------------------------

def proof_dir(root: Any) -> Path:
    return Path(root) / ".offgrid" / "command-center" / PROOF_DIR_NAME


def proof_path(root: Any, lang: str = DEFAULT_TARGET) -> Path:
    code = str(lang or DEFAULT_TARGET).strip().lower()
    if code not in LANGUAGE_CARDS:
        raise TranslationError(f"no language card for '{lang}'")
    return proof_dir(root) / f"{code}.json"


def device_id_path(root: Any) -> Path:
    return proof_dir(root) / "device.id"


def local_device_id(root: Any, *, create: bool = False) -> str:
    """Return this workspace device id, creating it only for a new proof."""
    path = device_id_path(root)
    try:
        if not is_link_like(path) and path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[0-9a-f]{32}", value):
                return value
    except OSError:
        pass
    if not create:
        return ""
    value = secrets.token_hex(16)
    try:
        write_private_text(path, value + "\n")
    except OSError:
        return ""
    return value


def load_proof(root: Any, lang: str = DEFAULT_TARGET) -> Optional[Dict[str, Any]]:
    """Read a saved proof card, or return ``None`` when absent or damaged."""
    try:
        path = proof_path(root, lang)
    except TranslationError:
        return None
    try:
        if is_link_like(path) or not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    return raw if isinstance(raw, dict) else None


def proof_summary(card: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Keep only safe, short fields for status output."""
    if not isinstance(card, Mapping):
        return None
    accuracy = card.get("accuracy") if isinstance(card.get("accuracy"), Mapping) else {}
    elapsed = card.get("elapsed_seconds") if isinstance(card.get("elapsed_seconds"), Mapping) else {}
    return {
        "language": str(card.get("language") or ""),
        "ok": bool(card.get("ok")),
        "reason": str(card.get("reason") or ""),
        "claim": str(card.get("claim") or "unverified"),
        "model_key": str(card.get("model_key") or "")[:80],
        "model_file": str(card.get("model_file") or "")[:120],
        "model_sha256": str(card.get("model_sha256") or ""),
        "model_size_gb": card.get("model_size_gb"),
        "platform": str(card.get("platform") or "")[:80],
        "device_label": str(card.get("device_label") or "")[:80],
        "checked_at": str(card.get("checked_at") or "")[:40],
        "accuracy": {
            "passed": int(accuracy.get("passed") or 0),
            "total": int(accuracy.get("total") or 0),
            "ratio": accuracy.get("ratio"),
        },
        "avg_seconds": elapsed.get("average"),
        "max_seconds": elapsed.get("max"),
        "suite_version": card.get("suite_version"),
    }


def _check_groups(output: str, groups: Sequence[Sequence[str]]) -> List[str]:
    folded = _fold(output)
    missing: List[str] = []
    for alternatives in groups:
        if not _has_term(folded, alternatives):
            missing.append("/".join(str(item) for item in alternatives))
    return missing


def run_language_proof(
    root: Any,
    lang: str,
    translate_fn: Callable[[str, str, str], str],
    *,
    model_key: str = "",
    model_size_gb: Optional[float] = None,
    model_file: Any = None,
    platform_name: Optional[str] = None,
    device_label: str = "",
    now: Optional[Callable[[], float]] = None,
    monotonic: Optional[Callable[[], float]] = None,
    card_path: Any = None,
) -> Dict[str, Any]:
    """Run the size, speed and accuracy spot-checks and save a proof card.

    The model size and SHA-256 come from a real local model file when
    ``model_file`` is given.  A self-reported size alone is not accepted for a
    passing proof.  The proof is bound to this workspace device id and the
    current platform.  A failed check is saved honestly with ``ok: False`` and
    the language stays unverified.  Nothing is downloaded or started here.
    """
    code = str(lang or "").strip().lower()
    if code not in LANGUAGE_CARDS:
        raise TranslationError(f"no language card for '{lang}'")
    spec = LANGUAGE_CARDS[code]
    now_fn = now or time.time
    mono_fn = monotonic or time.monotonic
    platform_label = str(platform_name or host_platform())
    started = mono_fn()

    file_path = Path(model_file).expanduser() if model_file not in (None, "") else None
    file_sha = ""
    size_value: Optional[float] = None
    if file_path is not None:
        if is_link_like(file_path) or not file_path.is_file():
            file_path = None
        else:
            file_sha = model_sha256_file(file_path) or ""
            size_value = model_size_gb_from_file(file_path)
    if size_value is None and model_size_gb is not None and not isinstance(model_size_gb, bool):
        try:
            candidate = float(model_size_gb)
        except (TypeError, ValueError):
            candidate = -1.0
        if candidate > 0:
            size_value = round(candidate, 4)
    device_id = local_device_id(root, create=True)

    card: Dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "language": code,
        "language_name": spec["name"],
        "suite_version": int(spec["suite_version"]),
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(now_fn()))),
        "ok": False,
        "reason": "",
        "message": "",
        "claim": "unverified",
        "model_key": _safe_text(model_key, 80),
        "model_file": file_path.name if file_path is not None else "",
        "model_sha256": file_sha,
        "model_size_gb": size_value,
        "device_id": device_id,
        "platform": platform_label,
        "device_label": _safe_text(device_label, 80),
        "limits": {
            "max_model_gb": spec["max_model_gb"],
            "max_avg_seconds": spec["max_avg_seconds"],
            "min_accuracy": spec["min_accuracy"],
            "mesh_max_bytes": MESH_MAX_BYTES,
        },
        "elapsed_seconds": {"checks": [], "total": None, "average": None, "max": None},
        "accuracy": {"passed": 0, "total": len(SPOT_CHECKS), "ratio": 0.0},
        "checks": [],
        "saved": False,
        "path": "",
    }

    def save() -> None:
        target = Path(card_path).expanduser() if card_path is not None else proof_path(root, code)
        card["path"] = str(target)
        try:
            write_private_text(
                target,
                json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            )
            card["saved"] = True
        except OSError as exc:
            card["saved"] = False
            card["save_error"] = _safe_text(exc, 200)

    if size_value is None:
        card["reason"] = "model_size_unknown"
        card["message"] = (
            "Give a real local model file with --model-file (or place it in "
            "the workspace models folder) before the proof can check size, "
            "speed and accuracy. A self-reported size is not accepted."
        )
        save()
        return card
    if size_value > float(spec["max_model_gb"]):
        card["reason"] = "model_too_large"
        card["message"] = (
            f"The model is {size_value:g} GB; the limit for {spec['name']} is "
            f"{spec['max_model_gb']:g} GB."
        )
        save()
        return card
    if len(file_sha) != 64:
        card["reason"] = "model_file_required"
        card["message"] = (
            "The proof needs a real local model file to record its size and "
            "SHA-256. A self-reported size is not accepted."
        )
        save()
        return card

    checks_out: List[Dict[str, Any]] = []
    times: List[float] = []
    passed = 0
    for check in SPOT_CHECKS:
        mark = mono_fn()
        output = ""
        error = ""
        missing: List[str] = []
        try:
            raw = translate_fn(check["text"], check["source"], check["target"])
            output = clean_translation_output(raw, source_text=check["text"])
            missing = _check_groups(output, check["groups"])
            ok = not missing
        except Exception as exc:  # noqa: BLE001 - proof reports every failure
            ok = False
            error = _safe_text(exc, 200) or exc.__class__.__name__
            missing = [group[0] for group in check["groups"]]
        seconds = round(max(0.0, float(mono_fn() - mark)), 3)
        times.append(seconds)
        if ok:
            passed += 1
        checks_out.append(
            {
                "id": check["id"],
                "source": check["source"],
                "target": check["target"],
                "input": check["text"],
                "output": output[:240],
                "ok": bool(ok),
                "seconds": seconds,
                "missing": missing,
                "error": error,
            }
        )

    total_checks = len(SPOT_CHECKS)
    ratio = round(passed / total_checks, 4) if total_checks else 0.0
    average = round(sum(times) / len(times), 3) if times else None
    maximum = round(max(times), 3) if times else None
    ordered = sorted(times)

    def percentile(share: float) -> Optional[float]:
        if not ordered:
            return None
        index = max(0, math.ceil(share * len(ordered)) - 1)
        return round(ordered[index], 3)

    p50 = percentile(0.5)
    p95 = percentile(0.95)
    first_check = round(times[0], 3) if times else None
    total = round(max(0.0, float(mono_fn() - started)), 3)
    speed_ok = average is not None and average <= float(spec["max_avg_seconds"])
    accuracy_ok = ratio >= float(spec["min_accuracy"])
    ok = bool(speed_ok and accuracy_ok)
    if ok:
        reason = "passed"
        message = (
            f"All {total_checks} spot-checks passed at {average:g} s average, "
            f"{p95:g} s p95 and {maximum:g} s max "
            f"with a {size_value:g} GB model."
        )
    elif not accuracy_ok:
        reason = "accuracy_failed"
        message = (
            f"Only {passed} of {total_checks} spot-checks passed; "
            f"{int(float(spec['min_accuracy']) * total_checks)} are required."
        )
    else:
        reason = "too_slow"
        message = (
            f"The average check took {average:g} s; the limit is "
            f"{spec['max_avg_seconds']:g} s."
        )
    card["ok"] = ok
    card["reason"] = reason
    card["message"] = message
    card["claim"] = "verified" if ok else "unverified"
    card["elapsed_seconds"] = {
        "checks": times,
        "total": total,
        "average": average,
        "max": maximum,
        "p50": p50,
        "p95": p95,
        "first": first_check,
        "budget_seconds": float(spec["max_avg_seconds"]),
        "within_budget": bool(speed_ok),
    }
    card["accuracy"] = {"passed": passed, "total": total_checks, "ratio": ratio}
    card["checks"] = checks_out
    save()
    return card


def language_status(
    root: Any,
    lang: str = DEFAULT_TARGET,
    *,
    platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Return whether *lang* is verified on this device, with the proof summary."""
    code = str(lang or "").strip().lower()
    local_id = local_device_id(root, create=False)
    base = {
        "code": code,
        "name": LANGUAGES.get(code, {}).get("name", code),
        "native_name": LANGUAGES.get(code, {}).get("native_name", code),
        "current_platform": str(platform_name or host_platform()),
        "device_bound": bool(local_id),
        "verified": False,
        "claim": "unverified",
        "reason": "no_proof",
        "label": "Not verified on this device",
        "roadmap": True,
        "roadmap_note": ROADMAP_NOTE,
        "verified_scope": "none",
        "verified_hardware": [],
        "proof": None,
    }
    if code not in LANGUAGE_CARDS:
        if code == "en":
            base.update(
                {
                    "role": "base",
                    "verified": None,
                    "claim": "base",
                    "reason": "base_language",
                    "label": "Base language",
                    "roadmap": False,
                    "roadmap_note": "",
                    "verified_scope": "base_language",
                }
            )
        return base
    spec = LANGUAGE_CARDS[code]
    card = load_proof(root, code)
    summary = proof_summary(card)
    base["proof"] = summary
    if card is None:
        return base
    platform_now = base["current_platform"]
    card_platform = str(card.get("platform") or "")
    card_device_id = str(card.get("device_id") or "")
    accuracy = card.get("accuracy") if isinstance(card.get("accuracy"), Mapping) else {}
    elapsed = card.get("elapsed_seconds") if isinstance(card.get("elapsed_seconds"), Mapping) else {}
    ratio = accuracy.get("ratio")
    average = elapsed.get("average")
    size_gb = card.get("model_size_gb")
    model_sha = str(card.get("model_sha256") or "")
    valid = (
        card.get("ok") is True
        and card.get("language") == code
        and int(card.get("suite_version") or 0) == int(spec["suite_version"])
        and isinstance(ratio, (int, float))
        and ratio >= float(spec["min_accuracy"])
        and isinstance(average, (int, float))
        and average <= float(spec["max_avg_seconds"])
        and isinstance(size_gb, (int, float))
        and 0 < size_gb <= float(spec["max_model_gb"])
        and re.fullmatch(r"[0-9a-f]{64}", model_sha) is not None
        and re.fullmatch(r"[0-9a-f]{32}", card_device_id) is not None
    )
    if not valid:
        base.update(
            {
                "reason": "proof_failed",
                "label": "Proof did not pass on this device",
            }
        )
        return base
    if card_platform != platform_now or not local_id or card_device_id != local_id:
        base.update(
            {
                "reason": "proof_is_for_another_device",
                "label": "Not verified on this device",
                "proof_platform": card_platform,
            }
        )
        return base
    base.update(
        {
            "verified": True,
            "claim": "verified",
            "reason": "passed",
            "label": "Verified on this device",
            "roadmap": False,
            "roadmap_note": "",
            "verified_scope": "this_device",
            "verified_hardware": [platform_now],
        }
    )
    return base


def languages_payload(root: Any, *, platform_name: Optional[str] = None) -> Dict[str, Any]:
    """Return the language list and the verification policy."""
    current = str(platform_name or host_platform())
    rows: List[Dict[str, Any]] = []
    rows.append(language_status(root, "en", platform_name=current))
    for code in LANGUAGE_CARDS:
        rows.append(language_status(root, code, platform_name=current))
    return {
        "ok": True,
        "current_platform": current,
        "default_source": "en",
        "first_target": DEFAULT_TARGET,
        "languages": rows,
        "mesh_limit_bytes": MESH_MAX_BYTES,
        "latency_budget_seconds": {
            code: float(spec["max_avg_seconds"])
            for code, spec in LANGUAGE_CARDS.items()
        },
        "roadmap": [
            {
                "id": "es-model-phone-proof",
                "status": "roadmap",
                "label": "Spanish model translation on phone hardware",
                "note": ROADMAP_NOTE,
            },
            {
                "id": "es-phone-voice",
                "status": "roadmap",
                "label": "Spanish reply voice on phone hardware",
                "note": SPANISH_VOICE_ROADMAP_NOTE,
            },
            {
                "id": "voice-to-voice-phone",
                "status": "roadmap",
                "label": "Voice-to-voice translation on phone hardware",
                "note": VOICE_TO_VOICE_ROADMAP_NOTE,
            },
            {
                "id": "ui-spanish-remaining",
                "status": "roadmap",
                "label": "Remaining Spanish interface panels and messages",
                "note": UI_ROADMAP_NOTE,
            },
        ],
        "policy": (
            "A language is marked verified only when a saved proof for this "
            "device passes model size, speed and accuracy spot-checks. No "
            "cloud, account or telemetry is used. Unverified items are roadmap, "
            "not promised phone features."
        ),
        "draft_note": (
            "An unverified translation is a draft. Do not rely on it for "
            "safety-critical or emergency communication."
        ),
    }


def model_size_gb_from_file(path: Any) -> Optional[float]:
    try:
        target = Path(path).expanduser()
        if is_link_like(target) or not target.is_file():
            return None
        return round(target.stat().st_size / (1024 ** 3), 4)
    except OSError:
        return None


def model_sha256_file(path: Any) -> Optional[str]:
    try:
        target = Path(path).expanduser()
        if is_link_like(target) or not target.is_file():
            return None
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def model_file_from_workspace(root: Any, model_key: str = "") -> Optional[Path]:
    """Find one GGUF model file in ``<root>/models`` when it is unambiguous."""
    models_dir = Path(root) / "models"
    key = str(model_key or "").strip().lower()
    try:
        if key:
            try:
                from .fullbundle import MODELS

                spec = MODELS.get(key)
                if isinstance(spec, dict) and spec.get("file"):
                    candidate = models_dir / str(spec["file"])
                    if candidate.is_file() and not is_link_like(candidate):
                        return candidate
            except Exception:
                pass
            for candidate in sorted(models_dir.glob("*.gguf")):
                if key in candidate.name.casefold() and candidate.is_file() and not is_link_like(candidate):
                    return candidate
        files = [
            path
            for path in sorted(models_dir.glob("*.gguf"))
            if path.is_file() and not is_link_like(path)
        ]
        if len(files) == 1:
            return files[0]
    except OSError:
        return None
    return None


def model_size_gb_from_workspace(root: Any, model_key: str = "") -> Optional[float]:
    """Find a GGUF model size in ``<root>/models`` when it is unambiguous."""
    found = model_file_from_workspace(root, model_key)
    return model_size_gb_from_file(found) if found is not None else None


__all__ = [
    "DEFAULT_TARGET",
    "LANGUAGES",
    "LANGUAGE_CARDS",
    "MAX_INPUT_CHARS",
    "MESH_MAX_BYTES",
    "SPOT_CHECKS",
    "SPOT_CHECK_SUITE_VERSION",
    "ROADMAP_NOTE",
    "SPANISH_VOICE_ROADMAP_NOTE",
    "VOICE_TO_VOICE_ROADMAP_NOTE",
    "UI_ROADMAP_NOTE",
    "TranslationError",
    "build_translation_messages",
    "clean_translation_output",
    "host_platform",
    "language_status",
    "languages_payload",
    "load_proof",
    "make_translate_fn",
    "device_id_path",
    "local_device_id",
    "model_file_from_workspace",
    "model_sha256_file",
    "model_size_gb_from_file",
    "model_size_gb_from_workspace",
    "pair_language",
    "proof_dir",
    "proof_path",
    "proof_summary",
    "run_language_proof",
    "translate_text",
    "translate_with_provider",
]
