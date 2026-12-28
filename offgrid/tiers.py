"""Tier stacking: adding hardware adds a layer, never replaces one.

Small tiers do what they are good at: a phone stays the always-on ears and
mouth (alerts, status, voice, simple questions).  A bigger device on the same
local network adds a thinking layer for harder questions.  Nothing is sent to
a cloud, an account or telemetry.

The stack is built from the measured local device (:class:`Capability`, see
``hardware.py``) plus the LAN peers the user already registered with
``offgrid fleet`` (:class:`offgrid.fleet.Peer`).  A peer is never asked to
replace the phone: the phone layer stays first and keeps the voice loop.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping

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
HAND_UP_WORDS = (
    "ask the laptop",
    "ask the server",
    "hand up",
    "use the big model",
    "think harder",
)
HARD_WORD_COUNT = 25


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
) -> Dict[str, Any]:
    return {
        "tier": tier,
        "tier_label": TIER_LABELS.get(tier, "LAN peer"),
        "label": label,
        "device": device,
        "ram_gb": round(float(ram_gb or 0.0), 2),
        "vram_gb": round(float(vram_gb or 0.0), 2),
        "model_key": model_key,
        "model": model_label,
        "role": ROLES.get(tier, "LAN peer layer: helps with harder questions on the local network"),
        "online": bool(online),
        "peer_url": peer_url,
        "cloud": False,
    }


def _peer_tier(peer: Mapping[str, Any]) -> str:
    declared = str(peer.get("tier") or "").strip().lower()
    if declared in FLEET_TIER_TO_LAYER:
        return FLEET_TIER_TO_LAYER[declared]
    if declared in TIER_LABELS:
        return declared
    try:
        ram = float(peer.get("ram_gb") or 0.0)
        vram = float(peer.get("vram_gb") or 0.0)
    except (TypeError, ValueError):
        ram, vram = 0.0, 0.0
    if ram <= 0 and vram <= 0:
        return "workhorse"  # unknown peer: treat as a helper layer, never as the top
    return device_tier(ram_gb=ram, vram_gb=vram)


def _peer_layer(peer: Mapping[str, Any]) -> Dict[str, Any]:
    tier = _peer_tier(peer)
    name = str(peer.get("name") or peer.get("url") or "LAN peer")
    last_error = str(peer.get("last_error") or "")
    models = peer.get("models") or ()
    model = str(models[0]) if models else "first model the peer reports"
    return _layer(
        tier=tier,
        label=name,
        device="LAN peer",
        ram_gb=float(peer.get("ram_gb") or 0.0),
        vram_gb=float(peer.get("vram_gb") or 0.0),
        model_key="",
        model_label=model,
        online=(not last_error),
        peer_url=str(peer.get("url") or ""),
    )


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
    peer_layers.sort(key=lambda layer: (TIER_ORDER.get(layer["tier"], 0), layer["label"]))
    layers = [local] + peer_layers
    stacked = bool(peer_layers)
    return {
        "local_tier": tier,
        "layers": layers,
        "stacked": stacked,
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
    lines.append(f"Its role: {first['role']}.")
    if not stacked:
        lines.append(
            "No bigger layer is registered yet. Add one on the local network when you "
            "want harder questions handled here: offgrid fleet add NAME --url http://LAN-IP:8776"
        )
    for layer in layers[1:]:
        state = "online" if layer["online"] else "offline (last call failed)"
        lines.append(
            f"Layer above: {layer['label']} ({layer['tier_label']}, {state}) "
            f"- {layer['role']}."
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


def route(question: str, stack: Mapping[str, Any]) -> Dict[str, Any]:
    """Decide locally whether a question stays here or goes up one layer.

    The phone always answers simple things itself.  Harder questions go to the
    next layer up on the local network when one is online.  No cloud fallback.
    """

    text = str(question or "").strip()
    lower = text.lower()
    layers = list(stack.get("layers") or [])
    local_tier = str(stack.get("local_tier") or (layers[0]["tier"] if layers else "phone"))
    local_rank = TIER_ORDER.get(local_tier, 1)

    why = ""
    want_up = False
    if any(word in lower for word in LOCAL_WORDS) and _word_limit(text) < HARD_WORD_COUNT:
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
        return {
            "route": "local",
            "target": layers[0]["label"] if layers else "this device",
            "tier": local_tier,
            "tier_label": TIER_LABELS.get(local_tier, "local"),
            "reason": why,
            "cloud": False,
        }

    higher = [
        layer
        for layer in layers[1:]
        if TIER_ORDER.get(layer["tier"], 0) > local_rank and layer.get("online", True)
    ]
    if not higher:
        offline = [layer["label"] for layer in layers[1:] if not layer.get("online", True)]
        reason = why + "; no higher layer is online, so the local layer tries it"
        if offline:
            reason += f" (offline: {', '.join(offline)})"
        return {
            "route": "local",
            "target": layers[0]["label"] if layers else "this device",
            "tier": local_tier,
            "tier_label": TIER_LABELS.get(local_tier, "local"),
            "reason": reason,
            "cloud": False,
        }
    target = higher[0]
    return {
        "route": "lan",
        "target": target["label"],
        "tier": target["tier"],
        "tier_label": target["tier_label"],
        "peer_url": target.get("peer_url", ""),
        "reason": why + "; handed up the local network",
        "cloud": False,
    }


def route_lines(decision: Mapping[str, Any]) -> List[str]:
    target = f"{decision['target']} ({decision['tier_label']})"
    if decision["route"] == "lan":
        head = f"Hand up to {target} over the local network."
    else:
        head = f"Answer on {target}."
    return [
        head,
        f"Why: {decision['reason']}.",
        "No cloud, no account, no telemetry.",
    ]
