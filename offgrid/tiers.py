"""Tier stacking: adding hardware adds a layer, never replaces one.

Small tiers do what they are good at: a phone stays the always-on ears and
mouth (alerts, status, voice, simple questions).  A bigger device on the same
local network adds a thinking layer for harder questions.  Nothing is sent to
a cloud, an account or telemetry.

The stack is built from the measured local device (:class:`Capability`, see
``hardware.py``) plus the LAN peers the user already registered with
``offgrid fleet`` (:class:`offgrid.fleet.Peer`).  A peer is never asked to
replace the phone: the phone layer stays first and keeps alerts and voice.

Routing is two-way:

* hand up: a hard or long question goes to the next online layer above the
  phone (a scrap cluster, Pi, mini-PC or server kind is named when known);
* hand down: when a layer is offline, overloaded, too hot, low on battery or
  fails a call, the question moves to the next lower online layer and finally
  back to the phone.  Alerts and voice never leave the phone.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .hardware import Capability
from .model_picker import TIER_LABELS, TIER_ORDER, device_tier, pick_for_capability

ROLES: Dict[str, str] = {
    "phone": "ears and mouth: always on, listens, answers simple things, hands hard questions up",
    "small_computer": "small local helper: scripts, short edits, first thinking layer",
    "workhorse": "thinking layer: multi-file edits, plans, reviews",
    "high_kit": "top thinking layer: large plans, reviews and image work on High-kit hardware",
}

# Fleet peer tiers come from hardware.classify(): minimal/modest/capable/workstation.
FLEET_TIER_TO_LAYER: Dict[str, str] = {
    "minimal": "phone",
    "modest": "small_computer",
    "capable": "workhorse",
    "workstation": "high_kit",
}

# Hardware kinds named in the stack.  A peer can declare ``kind``; when it does
# not, its name and tier give a conservative label.
KIND_LABELS: Dict[str, str] = {
    "phone": "phone",
    "scrap_cluster": "scrap cluster",
    "pi": "Pi",
    "mini_pc": "mini-PC",
    "server": "server",
    "computer": "computer",
}
KIND_ORDER: Dict[str, int] = {
    "phone": 0,
    "scrap_cluster": 1,
    "pi": 2,
    "mini_pc": 3,
    "server": 4,
    "computer": 2,
}
_KIND_ALIASES: Dict[str, str] = {
    "phone": "phone",
    "android": "phone",
    "tablet": "phone",
    "scrap": "scrap_cluster",
    "scrap_cluster": "scrap_cluster",
    "scrappy_cluster": "scrap_cluster",
    "cluster": "scrap_cluster",
    "pi": "pi",
    "raspberry_pi": "pi",
    "raspberrypi": "pi",
    "raspberry": "pi",
    "mini_pc": "mini_pc",
    "minipc": "mini_pc",
    "mini": "mini_pc",
    "mini_computer": "mini_pc",
    "laptop": "mini_pc",
    "desktop": "mini_pc",
    "nuc": "mini_pc",
    "server": "server",
    "rack": "server",
    "workstation": "server",
    "high_kit": "server",
    "computer": "computer",
}
_DEFAULT_KIND_BY_TIER: Dict[str, str] = {
    "phone": "phone",
    "small_computer": "pi",
    "workhorse": "mini_pc",
    "high_kit": "server",
}

# A peer that reports one of these is not healthy for a heavy hand-up call.
PEER_MAX_TEMPERATURE_C = 40.0
PEER_LOW_BATTERY_PERCENT = 20.0
PEER_MAX_QUEUE_DEPTH = 2

# Words that mean "this question needs the thinking layer".  The router is a
# simple, local, deterministic rule set: no model call, no network, no cloud.
HARD_WORDS = (
    "plan",
    "design",
    "refactor",
    "review",
    "architect",
    "migrate",
    "migration",
    "rewrite",
    "debug",
    "analyze",
    "analyse",
    "compare",
    "prove",
    "explain why",
    "multi-file",
    "whole repo",
    "report",
    "essay",
    "step by step",
    "trade-off",
    "tradeoff",
)
LOCAL_WORDS = (
    "alert",
    "status",
    "remind",
    "timer",
    "weather",
    "battery",
    "ping",
    "hello",
    "hi ",
)
# Alerts and voice commands are pinned to the phone: a bigger layer never takes
# them, even when a question also contains a hand-up word.
PINNED_LOCAL_WORDS = (
    "alert",
    "voice command",
    "voice alert",
    "listen",
    "speak",
    "read aloud",
    "read it aloud",
    "talk to me",
    "microphone",
    "wake word",
)
HAND_UP_WORDS = (
    "ask the laptop",
    "ask the server",
    "hand up",
    "use the big model",
    "think harder",
)
HARD_WORD_COUNT = 25
PHONE_KEEPS = ("alerts", "voice")


class TierError(ValueError):
    """Raised when a tier request names an unknown kind or layer."""


def _norm_kind(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[\s\-]+", "_", text)
    return _KIND_ALIASES.get(text, "")


def peer_kind(peer: Mapping[str, Any], tier: str = "") -> str:
    """Name the hardware kind of a peer without trusting a single field."""

    for key in ("kind", "device_kind", "device_type"):
        kind = _norm_kind(peer.get(key))
        if kind:
            return kind
    name = str(peer.get("name") or peer.get("label") or "").strip().lower()
    if "scrap" in name or "cluster" in name:
        return "scrap_cluster"
    if re.search(r"\bpi\b|raspberry", name):
        return "pi"
    if "mini" in name or re.search(r"\bnuc\b", name):
        return "mini_pc"
    if "server" in name or "workstation" in name or "rack" in name:
        return "server"
    if "phone" in name or "tablet" in name:
        return "phone"
    layer = tier
    if not layer:
        layer = _peer_tier(peer)
    return _DEFAULT_KIND_BY_TIER.get(layer, "computer")


def _layer(
    *,
    tier: str,
    label: str,
    device: str,
    ram_gb: float,
    vram_gb: float,
    model_key: str,
    model_label: str,
    online: bool = True,
    peer_url: str = "",
    kind: str = "",
    unavailable_reason: str = "",
    queue_depth: int = 0,
    battery_percent: Optional[float] = None,
    temperature_c: Optional[float] = None,
) -> Dict[str, Any]:
    layer_kind = kind or _DEFAULT_KIND_BY_TIER.get(tier, "computer")
    return {
        "tier": tier,
        "tier_label": TIER_LABELS.get(tier, "LAN peer"),
        "kind": layer_kind,
        "kind_label": KIND_LABELS.get(layer_kind, layer_kind),
        "label": label,
        "device": device,
        "ram_gb": round(float(ram_gb or 0.0), 2),
        "vram_gb": round(float(vram_gb or 0.0), 2),
        "model_key": model_key,
        "model": model_label,
        "role": ROLES.get(tier, "LAN peer layer: helps with harder questions on the local network"),
        "online": bool(online),
        "unavailable_reason": str(unavailable_reason or ""),
        "peer_url": peer_url,
        "queue_depth": int(queue_depth),
        "battery_percent": battery_percent,
        "temperature_c": temperature_c,
        "cloud": False,
    }


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _peer_tier(peer: Mapping[str, Any]) -> str:
    declared = str(peer.get("tier") or "").strip().lower()
    if declared in FLEET_TIER_TO_LAYER:
        return FLEET_TIER_TO_LAYER[declared]
    if declared in TIER_LABELS:
        return declared
    ram = _number(peer.get("ram_gb")) or 0.0
    vram = _number(peer.get("vram_gb")) or 0.0
    if ram <= 0 and vram <= 0:
        kind = peer_kind(peer, "workhorse")
        if kind == "scrap_cluster":
            return "small_computer"
        return "workhorse"  # unknown peer: treat as a helper layer, never as the top
    return device_tier(ram_gb=ram, vram_gb=vram)


def _peer_availability(peer: Mapping[str, Any]) -> tuple[bool, str]:
    """Return (online, plain reason) for a peer's current reported state."""

    last_error = str(peer.get("last_error") or "").strip()
    if last_error:
        return False, last_error
    if peer.get("available") is False:
        return False, str(peer.get("reason") or "marked unavailable")
    status = str(peer.get("status") or "").strip().lower()
    if status in ("offline", "down", "unavailable", "failed", "stopped"):
        return False, str(peer.get("reason") or status)
    queue_depth = _number(peer.get("queue_depth"))
    queue_limit = _number(peer.get("queue_limit"))
    if queue_depth is not None:
        if peer.get("queue_full") is True or peer.get("overloaded") is True:
            return False, f"queue is full ({int(queue_depth)} waiting)"
        if queue_limit is not None and queue_limit > 0 and queue_depth >= queue_limit:
            return False, f"queue is full ({int(queue_depth)} waiting)"
        if queue_limit is None and queue_depth >= PEER_MAX_QUEUE_DEPTH:
            return False, f"queue is full ({int(queue_depth)} waiting)"
    elif peer.get("queue_full") is True or peer.get("overloaded") is True:
        return False, "queue is full"
    if peer.get("busy") is True:
        return False, "busy with another task"
    temperature = _number(peer.get("temperature_c"))
    if temperature is not None and temperature >= PEER_MAX_TEMPERATURE_C:
        return False, f"too hot ({temperature:g} C)"
    if peer.get("thermal_paused") is True or peer.get("thermal") is True:
        return False, "paused for heat"
    battery = _number(peer.get("battery_percent"))
    charging = peer.get("charging")
    if battery is not None and charging is not True and battery <= PEER_LOW_BATTERY_PERCENT:
        return False, f"battery low ({battery:g}%)"
    return True, ""


def _peer_layer(peer: Mapping[str, Any]) -> Dict[str, Any]:
    tier = _peer_tier(peer)
    kind = peer_kind(peer, tier)
    name = str(peer.get("name") or peer.get("url") or "LAN peer")
    models = peer.get("models") or ()
    model = str(models[0]) if models else "first model the peer reports"
    online, why = _peer_availability(peer)
    queue_depth = _number(peer.get("queue_depth"))
    queue_count = int(queue_depth) if queue_depth is not None and queue_depth > 0 else 0
    return _layer(
        tier=tier,
        kind=kind,
        label=name,
        device="LAN peer",
        ram_gb=_number(peer.get("ram_gb")) or 0.0,
        vram_gb=_number(peer.get("vram_gb")) or 0.0,
        model_key="",
        model_label=model,
        online=online,
        unavailable_reason=why,
        peer_url=str(peer.get("url") or ""),
        queue_depth=queue_count,
        battery_percent=_number(peer.get("battery_percent")),
        temperature_c=_number(peer.get("temperature_c")),
    )


def _local_kind(tier: str) -> str:
    return "phone" if tier == "phone" else "computer"


def build_stack(
    capability: Capability,
    peers: Iterable[Any] = (),
    *,
    local_pick: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """Stack the local device layer plus every registered LAN peer layer."""

    selected = dict(local_pick) if local_pick is not None else pick_for_capability(capability)
    tier = (
        str(selected.get("device_tier") or "")
        or device_tier(
            android=bool(capability.android),
            machine=str(capability.machine or ""),
            ram_gb=float(capability.ram_gb or 0.0),
            vram_gb=float(capability.vram_gb or 0.0),
        )
    )
    local = _layer(
        tier=tier,
        kind=_local_kind(tier),
        label="this device",
        device=("phone" if capability.android else str(capability.machine or "computer")),
        ram_gb=float(capability.ram_gb or 0.0),
        vram_gb=float(capability.vram_gb or 0.0),
        model_key=str(selected.get("model_key") or ""),
        model_label=str(selected.get("model") or ""),
        online=True,
    )
    local["role"] = (
        "always-on ears and mouth: listens, answers simple things, hands hard questions up"
        if tier == "phone"
        else ROLES.get(tier, local["role"])
    )
    peer_layers: List[Dict[str, Any]] = []
    for peer in peers:
        data = peer.as_dict() if hasattr(peer, "as_dict") else dict(peer)
        if "url" not in data and "name" not in data:
            continue
        peer_layers.append(_peer_layer(data))
    peer_layers.sort(
        key=lambda layer: (
            TIER_ORDER.get(layer["tier"], 0),
            KIND_ORDER.get(layer["kind"], 0),
            layer["label"],
        )
    )
    layers = [local] + peer_layers
    stacked = bool(peer_layers)
    phone_keeps = list(PHONE_KEEPS) if tier == "phone" else []
    return {
        "local_tier": tier,
        "local_kind": local["kind"],
        "layers": layers,
        "stacked": stacked,
        "phone_keeps": phone_keeps,
        "cloud": False,
        "account": False,
        "telemetry": False,
        "plain": describe_stack(layers, local_tier=tier, stacked=stacked),
    }


def describe_stack(
    layers: List[Dict[str, Any]], *, local_tier: str, stacked: bool
) -> List[str]:
    lines: List[str] = []
    first = layers[0]
    lines.append(
        f"This device is the {first['tier_label']} layer ({first['device']}, "
        f"{first['ram_gb']:.1f} GB real RAM"
        + (f", model {first['model']}" if first.get("model") else "")
        + ")."
    )
    if local_tier == "phone":
        lines.append(
            "The phone stays the always-on ears and mouth: it listens, answers simple "
            "things and keeps the voice loop."
        )
        lines.append("The phone keeps alerts and voice, whatever bigger layers are online.")
    lines.append(f"Its role: {first['role']}.")
    if not stacked:
        lines.append(
            "No bigger layer is registered yet. Add one on the local network when you "
            "want harder questions handled here: offgrid fleet add NAME --url http://LAN-IP:8776"
        )
    for layer in layers[1:]:
        state = (
            "online"
            if layer["online"]
            else "offline (" + (layer.get("unavailable_reason") or "last call failed") + ")"
        )
        lines.append(
            f"Layer above: {layer['label']} ({layer['kind_label']}, {layer['tier_label']}, "
            f"{state}) - {layer['role']}."
        )
    if stacked:
        lines.append(
            "Adding hardware adds a layer; it never replaces the smaller tiers. "
            "The phone keeps its always-on job."
        )
    lines.append(
        "Nothing goes to a cloud, an account or telemetry. Questions only cross your "
        "local network to the layers listed above."
    )
    return lines


def _word_limit(question: str) -> int:
    return len([word for word in str(question or "").split() if word.strip()])


def _pinned_local(lower: str, text: str) -> bool:
    # Alerts and voice are pinned to the phone regardless of question length:
    # a long question that starts with "read aloud" still needs the phone.
    return any(word in lower for word in PINNED_LOCAL_WORDS)


def _kind_choices() -> str:
    return ", ".join(k for k in KIND_LABELS if k != "computer")


def _local_decision(
    layers: List[Dict[str, Any]],
    local_tier: str,
    why: str,
    *,
    handed_down: bool = False,
    fallback_from: str = "",
) -> Dict[str, Any]:
    local = layers[0]
    decision: Dict[str, Any] = {
        "route": "local",
        "target": local["label"],
        "tier": local_tier,
        "tier_label": TIER_LABELS.get(local_tier, "local"),
        "kind": local["kind"],
        "kind_label": local["kind_label"],
        "reason": why,
        "handed_up": False,
        "handed_down": bool(handed_down),
        "phone_keeps": list(PHONE_KEEPS) if local_tier == "phone" else [],
        "cloud": False,
    }
    if handed_down:
        decision["handed_down_from"] = fallback_from
    return decision


def route(
    question: str, stack: Mapping[str, Any], *, prefer: str = ""
) -> Dict[str, Any]:
    """Decide locally whether a question stays here or goes up one layer.

    The phone always answers simple things, alerts and voice commands itself.
    Harder questions go to the next layer up on the local network when one is
    online.  ``prefer`` asks for a layer kind (``scrap_cluster``, ``pi``,
    ``mini_pc`` or ``server``).  No cloud fallback.
    """

    text = str(question or "").strip()
    lower = text.lower()
    layers = list(stack.get("layers") or [])
    if not layers:
        raise TierError("the stack has no layers")
    local_tier = str(stack.get("local_tier") or layers[0]["tier"])
    local_rank = TIER_ORDER.get(local_tier, 1)

    why = ""
    want_up = False
    pinned = _pinned_local(lower, text)
    if pinned:
        why = "alerts and voice stay on the local layer: the phone keeps its always-on job"
    elif any(word in lower for word in LOCAL_WORDS) and _word_limit(text) < HARD_WORD_COUNT:
        why = "simple, always-on task: the local layer answers it"
    elif any(word in lower for word in HAND_UP_WORDS):
        want_up = True
        why = "the question asks for the bigger layer"
    elif any(word in lower for word in HARD_WORDS):
        want_up = True
        why = "the question needs planning or multi-file thinking"
    elif _word_limit(text) >= HARD_WORD_COUNT:
        want_up = True
        why = f"long question ({_word_limit(text)} words): a bigger layer handles it better"
    else:
        why = "short question: the local layer handles it"

    if not want_up:
        return _local_decision(layers, local_tier, why)

    prefer_key = ""
    if str(prefer or "").strip():
        prefer_key = _norm_kind(prefer)
        if not prefer_key or prefer_key not in KIND_LABELS or prefer_key == "computer":
            raise TierError(
                f"unknown layer kind '{prefer}'; choose from: {_kind_choices()}"
            )

    higher = [
        layer
        for layer in layers[1:]
        if TIER_ORDER.get(layer["tier"], 0) > local_rank and layer.get("online", True)
    ]
    eligible = higher
    if prefer_key:
        eligible = [layer for layer in higher if layer.get("kind") == prefer_key]
    if not eligible:
        offline = [layer["label"] for layer in layers[1:] if not layer.get("online", True)]
        if prefer_key:
            reason = (
                why
                + f"; no online {KIND_LABELS[prefer_key]} layer is above this device, "
                "so the local layer tries it"
            )
        else:
            reason = why + "; no higher layer is online, so the local layer tries it"
        if offline:
            reason += f" (offline: {', '.join(offline)})"
        return _local_decision(layers, local_tier, reason)
    target = eligible[0]
    return {
        "route": "lan",
        "target": target["label"],
        "tier": target["tier"],
        "tier_label": target["tier_label"],
        "kind": target["kind"],
        "kind_label": target["kind_label"],
        "peer_url": target.get("peer_url", ""),
        "reason": why + "; handed up the local network",
        "handed_up": True,
        "handed_down": False,
        "phone_keeps": list(PHONE_KEEPS) if local_tier == "phone" else [],
        "cloud": False,
    }


def _find_layer(layers: List[Dict[str, Any]], failed: str) -> Optional[Dict[str, Any]]:
    wanted = str(failed or "").strip()
    if not wanted:
        return None
    wanted_lower = wanted.casefold()
    for layer in layers[1:]:
        if str(layer.get("label") or "").casefold() == wanted_lower:
            return layer
        if str(layer.get("peer_url") or "").rstrip("/").casefold() == wanted_lower.rstrip("/"):
            return layer
    kind = _norm_kind(wanted)
    if kind:
        matches = [layer for layer in layers[1:] if layer.get("kind") == kind]
        if matches:
            # Prefer the highest online match, then the highest match.
            matches.sort(
                key=lambda layer: (
                    bool(layer.get("online", True)),
                    TIER_ORDER.get(layer["tier"], 0),
                    layer["label"],
                ),
                reverse=True,
            )
            return matches[0]
    return None


def hand_down(
    question: str, stack: Mapping[str, Any], *, failed: str = "", reason: str = ""
) -> Dict[str, Any]:
    """Hand a question down after a layer fails, is busy, hot or low on battery.

    ``failed`` names the layer (or layer kind) that could not take the task.
    When it is empty, the layer that :func:`route` would hand up to is used.
    The next lower online layer is chosen, and finally the local phone.  Alerts
    and voice commands never leave the phone.
    """

    text = str(question or "").strip()
    lower = text.lower()
    layers = list(stack.get("layers") or [])
    if not layers:
        raise TierError("the stack has no layers")
    local_tier = str(stack.get("local_tier") or layers[0]["tier"])
    local_rank = TIER_ORDER.get(local_tier, 1)

    if _pinned_local(lower, text):
        return _local_decision(
            layers,
            local_tier,
            "alerts and voice stay on the local layer: the phone keeps its always-on job",
        )

    base = route(text, stack)
    failed_name = str(failed or "").strip()
    if not failed_name:
        if base.get("route") != "lan":
            base["handed_down"] = False
            base["reason"] = (
                str(base.get("reason") or "the local layer handles it")
                + "; the question is already on the local layer, so there is nothing to hand down"
            )
            return base
        failed_name = str(base.get("target") or "")
    failed_layer = _find_layer(layers, failed_name)
    if failed_layer is None:
        names = ", ".join(str(layer["label"]) for layer in layers[1:]) or "none"
        raise TierError(
            f"no LAN layer named '{failed_name}'; registered layers: {names}"
        )

    failed_rank = TIER_ORDER.get(failed_layer["tier"], 0)
    lower_layers = [
        layer
        for layer in layers[1:]
        if layer is not failed_layer
        and layer.get("online", True)
        and TIER_ORDER.get(layer["tier"], 0) > local_rank
        and TIER_ORDER.get(layer["tier"], 0) < failed_rank
    ]
    lower_layers.sort(
        key=lambda layer: (
            TIER_ORDER.get(layer["tier"], 0),
            KIND_ORDER.get(layer["kind"], 0),
            layer["label"],
        ),
        reverse=True,
    )
    why = str(reason or "").strip() or "it did not answer"
    base_reason = str(base.get("reason") or "the question needs a bigger layer")
    # Keep the reason about the question, not the previous hand-up result.
    if "; handed up" in base_reason:
        base_reason = base_reason.split("; handed up", 1)[0]
    if "; no higher layer" in base_reason:
        base_reason = base_reason.split("; no higher layer", 1)[0]

    if lower_layers:
        target = lower_layers[0]
        return {
            "route": "lan",
            "target": target["label"],
            "tier": target["tier"],
            "tier_label": target["tier_label"],
            "kind": target["kind"],
            "kind_label": target["kind_label"],
            "peer_url": target.get("peer_url", ""),
            "reason": (
                base_reason
                + f"; {failed_layer['label']} could not take it ({why}); "
                + f"handed down to {target['label']} over the local network"
            ),
            "handed_up": False,
            "handed_down": True,
            "handed_down_from": failed_layer["label"],
            "handed_down_from_kind": failed_layer["kind"],
            "fallback_reason": why,
            "phone_keeps": list(PHONE_KEEPS) if local_tier == "phone" else [],
            "cloud": False,
        }

    decision = _local_decision(
        layers,
        local_tier,
        base_reason
        + f"; {failed_layer['label']} could not take it ({why}); "
        + "handed down to the local layer",
        handed_down=True,
        fallback_from=str(failed_layer["label"]),
    )
    decision["handed_down_from_kind"] = failed_layer["kind"]
    decision["fallback_reason"] = why
    return decision


def route_lines(decision: Mapping[str, Any]) -> List[str]:
    target = f"{decision['target']} ({decision['tier_label']})"
    if decision.get("handed_down"):
        origin = decision.get("handed_down_from") or "the bigger layer"
        if decision.get("route") == "lan":
            head = f"Hand down to {target} from {origin} over the local network."
        else:
            head = (
                f"Hand down to {target}: {origin} did not take it, "
                "so it stays on the local device."
            )
    elif decision.get("route") == "lan":
        head = f"Hand up to {target} over the local network."
    else:
        head = f"Answer on {target}."
    lines = [
        head,
        f"Why: {decision['reason']}.",
    ]
    if decision.get("phone_keeps"):
        lines.append("The phone keeps alerts and voice.")
    lines.append("No cloud, no account, no telemetry.")
    return lines
