"""Pick the best model that runs properly on this device.

The picker does not ask the user to choose a model.  It reads the real RAM,
free disk, chip type and (if known) the video memory, then chooses the
highest rung on the model ladder that fits with honest headroom:

  * the model file must fit on disk (download plus unpack/scratch room);
  * the model's working RAM must fit in **real** RAM and still leave room for
    the operating system and for heat/power headroom;
  * virtual RAM (zram, swap, page file) never counts.  It is slower, it adds
    heat, and it hides memory pressure instead of removing it;
  * a phone stays on the phone rungs (0.5B or the tested Qwen3.5-2B).  Bigger
    models go to a bigger device on the local network (see ``tiers.py``).

The ladder uses the bundled catalogue in ``fullbundle.MODELS``.  The phone
tier (Qwen3.5-2B) and the High-kit candidate (Meta Muse Glimmer 1.5, 30B) are
described here with the same facts that are written in ``docs/MODEL_KITS.md``.
Glimmer is a candidate only: it is never auto-installed or auto-picked below
the High-kit / server tier.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .fullbundle import MODELS
from .hardware import Capability

# Rungs from smallest to largest.  Order matters: the picker uses it to choose
# the highest rung that fits.
PHONE_MODEL_KEY = "2b"
GLIMMER_KEY = "glimmer"

PHONE_UPLOAD_REPO = "lmstudio-community/Qwen3.5-2B-GGUF"
PHONE_MODEL_FILE = "Qwen3.5-2B-Q4_K_M.gguf"
PHONE_MODEL_SHA256 = "0bfe35afc9f05b7fac3fa04925e051ac7939a42a8a17ea11afc99701bea825cc"

TIER_LABELS: Dict[str, str] = {
    "phone": "phone-hub",
    "small_computer": "small computer workhorse",
    "workhorse": "workhorse",
    "high_kit": "server / High-kit",
}

TIER_ORDER: Dict[str, int] = {
    "phone": 1,
    "small_computer": 2,
    "workhorse": 3,
    "high_kit": 4,
}

# How much free disk is needed on top of the model file: unpack/scratch room
# and the runtime's temporary files.
DISK_EXTRA_GB = 1.0


def _entry(
    key: str,
    *,
    label: str,
    tiers: List[str],
    file_gb: float,
    working_ram_gb: float,
    min_real_ram_gb: float,
    can: List[str],
    cannot: List[str],
    license_name: str,
    note: str,
    bundled: bool = True,
    candidate: bool = False,
    min_vram_gb: float = 0.0,
    repo: str = "",
    file: str = "",
    sha256: str = "",
    measured_on: str = "",
    speed_note: str = "",
    heat_note: str = "",
) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "tiers": list(tiers),
        "file_gb": round(float(file_gb), 2),
        "working_ram_gb": round(float(working_ram_gb), 2),
        "min_real_ram_gb": round(float(min_real_ram_gb), 2),
        "min_vram_gb": round(float(min_vram_gb), 2),
        "disk_needed_gb": round(float(file_gb) + DISK_EXTRA_GB, 2),
        "repo": repo,
        "file": file,
        "sha256": sha256,
        "license": license_name,
        "bundled": bundled,
        "candidate": candidate,
        "can": list(can),
        "cannot": list(cannot),
        "note": note,
        "measured_on": measured_on,
        "speed_note": speed_note,
        "heat_note": heat_note,
    }


def _from_bundle(key: str, **overrides: Any) -> Dict[str, Any]:
    """Build a ladder entry from fullbundle.MODELS (single source of truth)."""

    spec = MODELS[key]
    ram_text = str(spec.get("ram") or "")
    min_ram = spec.get("min_ram_gb")
    if min_ram is None:
        digits = ""
        for char in ram_text:
            if char.isdigit() or char == ".":
                digits += char
            elif digits:
                break
        min_ram = float(digits or 0.0)
    gb = float(spec.get("gb") or 0.0)
    base: Dict[str, Any] = dict(
        tiers=["workhorse", "high_kit"],
        working_ram_gb=gb + 1.5,
        min_real_ram_gb=float(min_ram),
        can=["answers questions and changes code on this machine"],
        cannot=["does not run properly below its RAM floor"],
        license_name="Apache-2.0",
        note=str(spec.get("note") or ""),
        repo=str(spec.get("repo") or ""),
        file=str(spec.get("file") or ""),
        sha256=str(spec.get("sha256") or ""),
    )
    base.update(overrides)
    return _entry(key, label=str(base.pop("label", "")), file_gb=gb, **base)


# Honest per-rung facts.  Sizes and RAM floors match docs/MODEL_KITS.md.
LADDER: List[Dict[str, Any]] = [
    _from_bundle(
        "0.5b",
        label="Qwen2.5-Coder 0.5B",
        tiers=["phone", "small_computer", "workhorse", "high_kit"],
        working_ram_gb=1.0,
        min_real_ram_gb=2.0,
        can=["quick questions, short answers, tiny edits", "runs on almost any phone or computer"],
        cannot=["weak at multi-file changes, planning and longer answers"],
        speed_note="fastest to download and load",
    ),
    _entry(
        PHONE_MODEL_KEY,
        label="Qwen3.5-2B (phone hub)",
        tiers=["phone"],
        file_gb=1.27,
        working_ram_gb=2.4,
        min_real_ram_gb=5.0,
        repo=PHONE_UPLOAD_REPO,
        file=PHONE_MODEL_FILE,
        sha256=PHONE_MODEL_SHA256,
        bundled=False,
        license_name="Apache-2.0",
        can=[
            "short voice-style answers (alerts, status, simple questions)",
            "always-on ears and mouth on a 6 GB phone",
            "hands harder questions to a bigger device on the local network",
        ],
        cannot=[
            "long essays or deep planning on the phone",
            "full agent tasks (the alert test missed fields)",
            "sustained generation without heat: keep answers short",
        ],
        measured_on="DOOGEE S41 Max, 5.62 GiB real RAM, Unisoc T606, 8 threads, Dec 28 2026",
        speed_note="3.7-4.4 tokens/sec; prompt about 10 tokens/sec; 13.7 s cold load",
        heat_note=(
            "282 s of generation: skin 53.5 C, SoC 76.4 C, battery 33.2 C, "
            "-59 mAh on a 2.5 W USB link; short answers only"
        ),
        note="phone-hub tier: tested on real hardware; not bundled in the desktop catalogue",
    ),
    _from_bundle(
        "3b",
        label="Qwen2.5-Coder 3B",
        tiers=["small_computer", "workhorse", "high_kit"],
        working_ram_gb=2.8,
        min_real_ram_gb=6.0,
        can=["scripts and single-file edits", "small computers (Pi 5, 8 GB mini PC)"],
        cannot=["multi-file changes and long reasoning"],
    ),
    _from_bundle(
        "7b",
        label="Qwen2.5-Coder 7B",
        tiers=["workhorse", "high_kit"],
        working_ram_gb=6.0,
        min_real_ram_gb=10.0,
        can=["multi-file edits and tool calls", "the recommended desktop default"],
        cannot=["does not fit small computers or phones"],
    ),
    _from_bundle(
        "12b",
        label="Mellum 12B-A2.5B Thinking",
        tiers=["workhorse", "high_kit"],
        working_ram_gb=10.0,
        min_real_ram_gb=15.0,
        can=["agentic coding with a 2.5B active path (MoE)", "fits a 16 GB laptop"],
        cannot=["does not fit a phone or an 8 GB small computer"],
    ),
    _from_bundle(
        "14b",
        label="Qwen2.5-Coder 14B",
        tiers=["workhorse", "high_kit"],
        working_ram_gb=12.0,
        min_real_ram_gb=20.0,
        can=["better plans and reviews", "needs a big machine"],
        cannot=["does not fit a 16 GB laptop"],
    ),
    _from_bundle(
        "35b",
        label="Qwen3.6-35B-A3B",
        tiers=["high_kit"],
        working_ram_gb=24.0,
        min_real_ram_gb=32.0,
        can=["high-end plans and reviews on a 32 GB machine", "needs a fast disk"],
        cannot=["does not fit smaller machines"],
        note=(
            "high-end bundled option: 35B total with ~3B active (MoE), Apache-2.0; "
            "needs a 32 GB machine and a fast disk"
        ),
    ),
    _from_bundle(
        "80b",
        label="Qwen3-Next-80B-A3B",
        tiers=["high_kit"],
        working_ram_gb=56.0,
        min_real_ram_gb=64.0,
        can=["opt-in maximum on a 64 GB+ machine with a very fast disk"],
        cannot=["does not fit anything smaller"],
    ),
    _entry(
        GLIMMER_KEY,
        label="Meta Muse Glimmer 1.5 (candidate)",
        tiers=["high_kit"],
        file_gb=19.0,
        working_ram_gb=22.0,
        min_real_ram_gb=32.0,
        min_vram_gb=24.0,
        repo="ollama/muse-glimmer-1.5",
        file="",
        sha256="",
        license_name="Apache 2.0",
        bundled=False,
        candidate=True,
        can=[
            "text and images with up to 1M tokens of context",
            "High kit / small-server-room tier only (single 24 GB GPU or 32 GB memory machine)",
        ],
        cannot=[
            "not a phone, Pi or Broke Boy brain",
            "not in the bundled model catalogue; not covered by the embedded resource guard",
            "do not promise it in any kit for sale before the hardware tests pass",
        ],
        note="candidate only: named on fitting High-kit hardware, never auto-installed",
    ),
]

# Glimmer is a candidate: name it only above the tested bundled High-kit rung
# (35B) and below the opt-in 80B maximum.
_LADDER_ORDER = ["0.5b", "2b", "3b", "7b", "12b", "14b", "35b", "glimmer", "80b"]
LADDER.sort(key=lambda item: _LADDER_ORDER.index(item["key"]))
BY_KEY: Dict[str, Dict[str, Any]] = {item["key"]: item for item in LADDER}


class PickerError(ValueError):
    """Raised when the picker is asked about an unknown model key."""


def ladder_keys() -> List[str]:
    return [item["key"] for item in LADDER]


def device_tier(
    *,
    android: bool = False,
    machine: str = "",
    ram_gb: float = 0.0,
    vram_gb: float = 0.0,
) -> str:
    """Name the tier of a device from its measured parts."""

    if android:
        return "phone"
    if vram_gb >= 24.0 or ram_gb >= 32.0:
        return "high_kit"
    # A small device is small because of its RAM, not its CPU.  A 16 GB Apple
    # Silicon laptop or arm server is a workhorse, not a Pi.
    if 0.0 < ram_gb < 9.0:
        return "small_computer"
    return "workhorse"


def model_fits(
    model: Dict[str, Any],
    *,
    ram_gb: float,
    disk_free_gb: float = 0.0,
    vram_gb: float = 0.0,
) -> bool:
    """True when a model runs properly here (not just loads)."""

    ram = float(ram_gb or 0.0)
    vram = float(vram_gb or 0.0)
    disk = float(disk_free_gb or 0.0)
    min_vram = float(model.get("min_vram_gb") or 0.0)
    vram_ok = min_vram > 0 and vram >= min_vram
    if not vram_ok:
        if ram < float(model["min_real_ram_gb"]):
            return False
        if ram < float(model["working_ram_gb"]):
            return False
    if disk > 0 and disk < float(model["disk_needed_gb"]):
        return False
    return True


def fits_properly(model_key: str, capability: Capability) -> Dict[str, Any]:
    """Check one model key against a probed device, with plain-word reasons."""

    model = BY_KEY.get(model_key)
    if model is None:
        raise PickerError(f"unknown model '{model_key}'; choose from: {', '.join(ladder_keys())}")
    ram = float(capability.ram_gb or 0.0)
    disk = float(capability.disk_free_gb or 0.0)
    vram = float(capability.vram_gb or 0.0)
    device = device_tier(
        android=bool(capability.android),
        machine=str(capability.machine or ""),
        ram_gb=ram,
        vram_gb=vram,
    )
    reasons: List[str] = []
    if device not in model["tiers"]:
        reasons.append(
            f"{model['label']} is not for the {TIER_LABELS[device]} tier"
        )
    if not model_fits(model, ram_gb=ram, disk_free_gb=disk, vram_gb=vram):
        if float(model.get("min_vram_gb") or 0.0) > 0 and vram >= float(model["min_vram_gb"]):
            pass
        elif ram < float(model["min_real_ram_gb"]):
            reasons.append(
                f"{model['label']} needs {model['min_real_ram_gb']:.1f} GB real RAM; "
                f"this device has {ram:.1f} GB"
            )
        elif ram < float(model["working_ram_gb"]):
            reasons.append(f"{model['label']} needs {model['working_ram_gb']:.1f} GB of working RAM")
        if 0 < disk < float(model["disk_needed_gb"]):
            reasons.append(
                f"{model['label']} needs {model['disk_needed_gb']:.1f} GB free disk; "
                f"this device has {disk:.1f} GB"
            )
    return {
        "model_key": model_key,
        "label": model["label"],
        "fits": not reasons,
        "reasons": reasons,
        "device_tier": device,
    }


def _plain_words(
    model: Dict[str, Any],
    *,
    tier: str,
    ram_gb: float,
    disk_free_gb: float,
    vram_gb: float,
    virtual_ram_gb: float,
) -> List[str]:
    label = model["label"]
    headroom = round(ram_gb - float(model["working_ram_gb"]), 1)
    lines = [
        f"Device tier: {TIER_LABELS[tier]}.",
        (
            f"Picked {label}: file {model['file_gb']:.2f} GB, working RAM about "
            f"{model['working_ram_gb']:.1f} GB, leaving {headroom:.1f} GB of real RAM "
            f"for the system and cooling on this {ram_gb:.1f} GB device."
        ),
    ]
    if 0 < disk_free_gb:
        lines.append(
            f"Disk: {disk_free_gb:.1f} GB free; needs {model['disk_needed_gb']:.1f} GB "
            f"(model file plus {DISK_EXTRA_GB:.0f} GB for unpack/scratch room)."
        )
    else:
        lines.append(
            f"Disk: free space was not reported; check that at least "
            f"{model['disk_needed_gb']:.1f} GB is free before installing."
        )
    if float(model.get("min_vram_gb") or 0.0) > 0:
        lines.append(
            f"Needs a {model['min_vram_gb']:.0f} GB GPU or "
            f"{model['min_real_ram_gb']:.0f} GB real RAM (this device has {vram_gb:.0f} GB VRAM)."
        )
    if virtual_ram_gb > 0:
        lines.append(
            f"Virtual RAM ({virtual_ram_gb:.1f} GB of zram/swap) is not counted: "
            "it is slower and adds heat. Sizing uses real RAM only."
        )
    lines.append("It can: " + "; ".join(model["can"]) + ".")
    lines.append("It cannot: " + "; ".join(model["cannot"]) + ".")
    if model.get("speed_note"):
        lines.append("Speed: " + str(model["speed_note"]) + ".")
    if model.get("heat_note"):
        lines.append("Heat/power: " + str(model["heat_note"]) + ".")
    if model.get("candidate"):
        lines.append(
            "This is a candidate model: OffGrid does not download it for you and "
            "does not make it a default."
        )
    return lines


def pick(
    ram_gb: float,
    *,
    disk_free_gb: float = 0.0,
    vram_gb: float = 0.0,
    android: bool = False,
    machine: str = "",
    cpu_count: int = 1,
    virtual_ram_gb: float = 0.0,
) -> Dict[str, Any]:
    """Choose the best model that runs properly on this device.

    ``virtual_ram_gb`` is accepted only so the result can say it was ignored.
    It is never added to the real RAM used for sizing.
    """

    ram = max(0.0, float(ram_gb or 0.0))
    disk = max(0.0, float(disk_free_gb or 0.0))
    vram = max(0.0, float(vram_gb or 0.0))
    virtual = max(0.0, float(virtual_ram_gb or 0.0))
    tier = device_tier(android=android, machine=machine, ram_gb=ram, vram_gb=vram)

    fitting: List[Dict[str, Any]] = []
    too_big: List[Dict[str, Any]] = []
    for model in LADDER:
        if tier not in model["tiers"]:
            if TIER_ORDER.get(model["tiers"][-1], 0) > TIER_ORDER.get(tier, 0):
                too_big.append(
                    {
                        "model_key": model["key"],
                        "label": model["label"],
                        "reason": f"not for the {TIER_LABELS[tier]} tier",
                    }
                )
            continue
        if model_fits(model, ram_gb=ram, disk_free_gb=disk, vram_gb=vram):
            fitting.append(model)
        else:
            reason = (
                f"needs {model['min_real_ram_gb']:.1f} GB real RAM"
                if ram < float(model["min_real_ram_gb"])
                else (
                    f"needs {model['disk_needed_gb']:.1f} GB free disk"
                    if 0 < disk < float(model["disk_needed_gb"])
                    else f"needs {model['working_ram_gb']:.1f} GB working RAM"
                )
            )
            too_big.append(
                {"model_key": model["key"], "label": model["label"], "reason": reason}
            )

    warnings: List[str] = []
    if virtual > 0:
        warnings.append(
            f"virtual RAM ({virtual:.1f} GB) is ignored: it is slower and adds heat"
        )
    if disk <= 0:
        warnings.append("free disk space was not reported; disk fit was not checked")
    if ram <= 0:
        warnings.append("real RAM could not be read; using the tiny starter is not confirmed safe")

    chosen = fitting[-1] if fitting else None
    result: Dict[str, Any] = {
        "device_tier": tier,
        "device_label": TIER_LABELS[tier],
        "ram_gb": round(ram, 2),
        "virtual_ram_ignored_gb": round(virtual, 2),
        "vram_gb": round(vram, 2),
        "disk_free_gb": round(disk, 2),
        "cpu_count": int(cpu_count or 0),
        "android": bool(android),
        "fits": chosen is not None,
        "model_key": chosen["key"] if chosen else None,
        "model": chosen["label"] if chosen else "",
        "file_gb": chosen["file_gb"] if chosen else 0.0,
        "working_ram_gb": chosen["working_ram_gb"] if chosen else 0.0,
        "headroom_gb": (
            round(ram - float(chosen["working_ram_gb"]), 2) if chosen else 0.0
        ),
        "disk_needed_gb": chosen["disk_needed_gb"] if chosen else 0.0,
        "disk_ok": (None if (chosen is None or disk <= 0) else disk >= chosen["disk_needed_gb"]),
        "can": list(chosen["can"]) if chosen else [],
        "cannot": list(chosen["cannot"]) if chosen else [],
        "bundled": bool(chosen.get("bundled", True)) if chosen else False,
        "warnings": warnings,
        "too_big": too_big,
        "lower_fits": [m["key"] for m in fitting[:-1]] if chosen else [],
        "plain": [],
        "why": "",
    }
    if chosen is not None:
        result["plain"] = _plain_words(
            chosen,
            tier=tier,
            ram_gb=ram,
            disk_free_gb=disk,
            vram_gb=vram,
            virtual_ram_gb=virtual,
        )
        result["why"] = (
            f"{chosen['label']} uses about {chosen['working_ram_gb']:.1f} GB while it works "
            f"on this {ram:.1f} GB {TIER_LABELS[tier]} device; it is the highest rung that "
            "runs properly here with room left for the system and cooling."
        )
        if too_big:
            nxt = too_big[0]
            result["next_step"] = (
                f"Next model up: {nxt['label']} ({nxt['reason']})."
            )
    else:
        result["why"] = (
            "No model runs properly on this device alone. Use it as a thin client "
            "(ears and mouth) and send questions to a stronger device on your local network."
        )
        result["plain"] = [
            f"Device tier: {TIER_LABELS[tier]}.",
            f"Real RAM: {ram:.1f} GB (virtual RAM is not counted).",
            result["why"],
            "No cloud, no account, no telemetry.",
        ]
    return result


def pick_for_capability(capability: Capability) -> Dict[str, Any]:
    """Pick for a measured :class:`offgrid.hardware.Capability`."""

    return pick(
        capability.ram_gb,
        disk_free_gb=capability.disk_free_gb,
        vram_gb=capability.vram_gb,
        android=capability.android,
        machine=capability.machine,
        cpu_count=capability.cpu_count,
    )


def plain_lines(result: Dict[str, Any]) -> List[str]:
    """Render a pick result as short plain lines for the terminal."""

    lines = list(result.get("plain") or [])
    for warning in result.get("warnings") or []:
        lines.append("Note: " + warning + ".")
    if result.get("next_step"):
        lines.append(str(result["next_step"]))
    return lines


def download_spec(model_key: str) -> Dict[str, str]:
    """Return the repo/file/sha256/url for a model key, for the easy installer."""

    model = BY_KEY.get(model_key)
    if model is None:
        raise PickerError(f"unknown model '{model_key}'")
    repo = str(model["repo"])
    file_name = str(model["file"])
    if not repo or not file_name:
        raise PickerError(f"{model['label']} has no direct download; install it by hand")
    url = f"https://huggingface.co/{repo}/resolve/main/{file_name}"
    return {"repo": repo, "file": file_name, "sha256": str(model["sha256"]), "url": url}
