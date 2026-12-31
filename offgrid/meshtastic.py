"""Meshtastic alert bridge: sensor alert -> hub -> mesh -> phone.

This is a local bridge, not a hosted service. It reads a real alert from the RV
Hub loopback API (or takes text), prepares a short alert for a **private**
Meshtastic channel, and either shows it in test mode or sends it to a local
Meshtastic gateway on loopback. No cloud, account, or API key is used.

Rules:
  * Simulated hub data is never sent. Simulated alerts cannot mix with real ones.
  * Private channel name + key is the default for alerts.
  * LongFast is a public channel. It is a bonus only, allowed only when the user
    explicitly opts in, and the status says it is public.
  * Coverage depends only on the nodes the customer owns and places. OffGrid
    never promises coverage from other people's nodes.
  * Test mode sends nothing.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .private import ensure_private_dir, harden_file, write_private_text
from .providers import is_loopback, local_http_opener

PUBLIC_CHANNEL = "LongFast"
CHANNEL_FILE = Path(".offgrid") / "meshtastic-channel.json"
MAX_ALERT_TEXT = 200
COVERAGE_LINE = (
    "Coverage depends only on the nodes you own and place. OffGrid does not "
    "promise coverage from other people's nodes."
)
SAFETY_LINE = (
    "A radio alert is not a substitute for emergency services. For a critical "
    "alert, call local emergency services and get to safety first."
)


class MeshtasticError(ValueError):
    """A bridge input or send failed, with a plain reason."""


def _clean_key(key: Any) -> str:
    text = str(key or "").strip()
    if not text:
        raise MeshtasticError(
            "a private channel needs a key; put it in a private file and pass --key-file"
        )
    raw: Optional[bytes] = None
    try:
        if all(ch in "0123456789abcdefABCDEF" for ch in text) and len(text) % 2 == 0:
            raw = bytes.fromhex(text)
    except ValueError:
        raw = None
    if raw is None:
        try:
            raw = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            raw = None
    if raw is None or len(raw) not in (16, 32):
        raise MeshtasticError(
            "channel key must be base64 or hex for 16 or 32 bytes (a Meshtastic private key)"
        )
    return text


def key_fingerprint(key: str) -> str:
    return hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:12]


def validate_channel(
    name: Any,
    key: Any = "",
    *,
    allow_public: bool = False,
) -> Dict[str, Any]:
    channel_name = str(name or "").strip()
    if not channel_name:
        raise MeshtasticError("channel name is required")
    if len(channel_name) > 40:
        raise MeshtasticError("channel name must be 40 characters or fewer")
    public = channel_name.lower() == PUBLIC_CHANNEL.lower()
    if public and not allow_public:
        raise MeshtasticError(
            "LongFast is a public channel that nearby nodes can read. Use a private "
            "channel name and key for alerts. LongFast is allowed only as an explicit "
            "bonus with --public-longfast."
        )
    if public:
        return {
            "name": PUBLIC_CHANNEL,
            "key": "",
            "public": True,
            "private": False,
            "warning": "PUBLIC channel: nearby Meshtastic users can read these alerts. Use only as a bonus.",
        }
    clean_key = _clean_key(key)
    return {
        "name": channel_name,
        "key": clean_key,
        "public": False,
        "private": True,
        "warning": "",
    }


def _channel_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / CHANNEL_FILE


def save_channel(
    workspace: Any,
    name: Any,
    key: Any = "",
    *,
    allow_public: bool = False,
) -> Dict[str, Any]:
    channel = validate_channel(name, key, allow_public=allow_public)
    path = _channel_path(workspace)
    try:
        ensure_private_dir(path.parent)
        write_private_text(
            path,
            json.dumps(channel, indent=2, sort_keys=True) + "\n",
        )
        harden_file(path)
    except OSError as exc:
        raise MeshtasticError(f"could not save the private channel file: {exc}") from None
    return public_channel_view(channel)


def load_channel(workspace: Any) -> Optional[Dict[str, Any]]:
    path = _channel_path(workspace)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise MeshtasticError(
            f"the saved channel file could not be read: {path}. Run setup-channel again."
        ) from None
    if not isinstance(data, dict) or not data.get("name"):
        raise MeshtasticError("the saved channel file is incomplete. Run setup-channel again.")
    return validate_channel(
        data.get("name"),
        data.get("key", ""),
        allow_public=bool(data.get("public")),
    )


def public_channel_view(channel: Mapping[str, Any]) -> Dict[str, Any]:
    """Channel details safe to print. Never includes the key."""
    key = str(channel.get("key") or "")
    return {
        "name": channel.get("name", ""),
        "public": bool(channel.get("public")),
        "private": bool(channel.get("private", not channel.get("public"))),
        "key_set": bool(key),
        "key_fingerprint": key_fingerprint(key) if key else "",
        "warning": channel.get("warning", ""),
    }


def format_alert_text(alert: Mapping[str, Any]) -> str:
    severity = str(alert.get("severity") or "warning").lower()
    title = str(alert.get("title") or alert.get("name") or "Sensor alert").strip()
    detail = str(alert.get("detail") or alert.get("message") or "").strip()
    source = str(alert.get("source") or "rv-hub").strip()
    parts = [f"OFFGRID ALERT [{severity.upper()}]", title]
    if detail:
        parts.append(detail)
    parts.append(f"source: {source}")
    text = " - ".join(parts)
    if severity == "critical":
        text += " Call emergency services if anyone is in danger."
    if len(text) > MAX_ALERT_TEXT:
        text = text[: MAX_ALERT_TEXT - 3].rstrip() + "..."
    return text


def alerts_from_hub_state(state: Mapping[str, Any], source: str = "rv-hub") -> List[Dict[str, Any]]:
    """Take real alerts from an RV Hub state. Simulated states are refused."""
    if not isinstance(state, Mapping):
        raise MeshtasticError("hub state must be a JSON object")
    if state.get("simulated") is True:
        raise MeshtasticError(
            "the RV Hub is in SIMULATED mode. Simulated alerts are never sent to the mesh. "
            "Connect a real hardware adapter first."
        )
    alerts = state.get("alerts")
    if not isinstance(alerts, list):
        alerts = []
    out: List[Dict[str, Any]] = []
    for item in alerts:
        if not isinstance(item, Mapping):
            continue
        out.append(
            {
                "key": str(item.get("key") or ""),
                "severity": str(item.get("severity") or "warning"),
                "title": str(item.get("title") or item.get("key") or "Sensor alert"),
                "detail": str(item.get("detail") or ""),
                "source": source,
                "simulated": False,
            }
        )
    return out


def read_hub_state(
    hub_url: str = "http://127.0.0.1:8787",
    *,
    token: str = "",
    opener: Optional[Any] = None,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    url = str(hub_url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise MeshtasticError("hub URL must start with http:// or https://")
    if not is_loopback(url):
        raise MeshtasticError("hub URL must be on this computer (loopback only)")
    headers = {"accept": "application/json"}
    if token:
        headers["x-rv-hub-token"] = token
    request = urllib.request.Request(url + "/api/state", headers=headers, method="GET")
    client = opener or local_http_opener()
    try:
        with client.open(request, timeout=timeout) as response:
            payload = response.read(2 * 1024 * 1024 + 1)
        if len(payload) > 2 * 1024 * 1024:
            raise MeshtasticError("hub state reply is too large")
        data = json.loads(payload.decode("utf-8"))
    except MeshtasticError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MeshtasticError(f"could not read the RV Hub at {url}: {exc}") from None
    except (ValueError, UnicodeDecodeError):
        raise MeshtasticError("the RV Hub did not return JSON") from None
    if not isinstance(data, dict):
        raise MeshtasticError("the RV Hub returned an unexpected answer")
    return data


def test_delivery(channel: Mapping[str, Any], text: str) -> Dict[str, Any]:
    view = public_channel_view(channel)
    public = bool(view["public"])
    lines = [
        "TEST MODE: nothing was sent.",
        f"Channel: {view['name']}" + (" (PUBLIC)" if public else " (private)"),
        f"Message: {text}",
        COVERAGE_LINE,
        SAFETY_LINE,
    ]
    if public:
        lines.insert(2, view["warning"])
    return {
        "ok": True,
        "mode": "test",
        "sent": False,
        "simulated": False,
        "channel": view,
        "text": text,
        "coverage": COVERAGE_LINE,
        "safety": SAFETY_LINE,
        "plain": lines,
    }


def build_gateway_payload(channel: Mapping[str, Any], text: str) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "channel": channel.get("name", ""),
        "public": bool(channel.get("public")),
        "text": text,
    }
    if channel.get("key"):
        payload["key"] = channel.get("key")
    return payload


def send_via_gateway(
    gateway_url: str,
    channel: Mapping[str, Any],
    text: str,
    *,
    opener: Optional[Any] = None,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    url = str(gateway_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise MeshtasticError(
            "meshtastic gateway URL must be http:// or https:// on this computer"
        )
    if not is_loopback(url):
        raise MeshtasticError(
            "meshtastic gateway must be a local loopback address (for example "
            "http://127.0.0.1:8788/send) so the alert stays on your own radio bridge"
        )
    payload = build_gateway_payload(channel, text)
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"content-type": "application/json", "accept": "application/json"},
        method="POST",
    )
    client = opener or local_http_opener()
    try:
        with client.open(request, timeout=timeout) as response:
            raw = response.read(64 * 1024)
        result = json.loads(raw.decode("utf-8")) if raw else {}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MeshtasticError(
            f"the local Meshtastic gateway did not accept the alert: {exc}"
        ) from None
    except (ValueError, UnicodeDecodeError):
        raise MeshtasticError("the local Meshtastic gateway did not return JSON") from None
    view = public_channel_view(channel)
    lines = [
        "Alert handed to the local Meshtastic gateway.",
        f"Channel: {view['name']}" + (" (PUBLIC)" if view["public"] else " (private)"),
        f"Message: {text}",
        COVERAGE_LINE,
    ]
    if view["public"]:
        lines.insert(1, view["warning"])
    return {
        "ok": True,
        "mode": "send",
        "sent": True,
        "simulated": False,
        "channel": view,
        "text": text,
        "gateway": url,
        "gateway_reply": result if isinstance(result, dict) else {},
        "coverage": COVERAGE_LINE,
        "safety": SAFETY_LINE,
        "plain": lines,
    }


def bridge_status(workspace: Any, gateway: str = "") -> Dict[str, Any]:
    try:
        channel = load_channel(workspace)
        channel_error = ""
    except MeshtasticError as exc:
        channel = None
        channel_error = str(exc)
    view = public_channel_view(channel) if channel else None
    gateway_url = str(gateway or "").strip()
    return {
        "test_mode_default": True,
        "channel": view,
        "channel_error": channel_error,
        "gateway": gateway_url,
        "gateway_loopback": bool(gateway_url) and is_loopback(gateway_url),
        "coverage": COVERAGE_LINE,
        "safety": SAFETY_LINE,
        "plain": [
            "Meshtastic alert bridge",
            "  Mode: test mode by default. Add --send to hand an alert to your local gateway.",
            "  Channel: "
            + (
                f"{view['name']} ({'PUBLIC bonus' if view['public'] else 'private'})"
                if view
                else (channel_error or "not set up yet. Run: offgrid meshtastic setup-channel --channel-name NAME --key-file FILE")
            ),
            "  Gateway: "
            + (
                f"{gateway_url} ({'local' if is_loopback(gateway_url) else 'not local - refused'})"
                if gateway_url
                else "not set (needed only for --send)"
            ),
            f"  {COVERAGE_LINE}",
            f"  {SAFETY_LINE}",
        ],
    }


def format_status(data: Mapping[str, Any]) -> List[str]:
    """Plain lines from bridge_status()."""
    return list(data.get("plain") or [])


def format_alert_result(result: Mapping[str, Any]) -> List[str]:
    """Plain lines from test_delivery() or send_via_gateway()."""
    return list(result.get("plain") or [])


def send_alert(
    workspace: Any,
    *,
    text: Optional[str] = None,
    hub_state: Optional[Mapping[str, Any]] = None,
    hub_url: str = "",
    hub_token: str = "",
    gateway: str = "",
    send: bool = False,
    opener: Optional[Any] = None,
) -> Dict[str, Any]:
    channel = load_channel(workspace)
    if channel is None:
        raise MeshtasticError(
            "no private alert channel is set up. Run: offgrid meshtastic "
            "setup-channel --channel-name NAME --key-file FILE"
        )
    if text is None:
        if hub_state is None:
            if hub_url:
                hub_state = read_hub_state(hub_url, token=hub_token, opener=opener)
            else:
                raise MeshtasticError("give --message, or use --from-hub to read the RV Hub")
        alerts = alerts_from_hub_state(hub_state)
        if not alerts:
            raise MeshtasticError("the RV Hub has no real alerts to send")
        # Send the most severe alert first; keep the rest out of a single short text.
        rank = {"critical": 0, "warning": 1, "info": 2}
        alerts.sort(key=lambda item: rank.get(item["severity"].lower(), 1))
        text = format_alert_text(alerts[0])
    clean_text = str(text or "").strip()
    if not clean_text:
        raise MeshtasticError("alert text is empty")
    if len(clean_text) > MAX_ALERT_TEXT:
        clean_text = clean_text[: MAX_ALERT_TEXT - 3].rstrip() + "..."
    if not send:
        return test_delivery(channel, clean_text)
    if not gateway:
        raise MeshtasticError(
            "no local Meshtastic gateway is set. Add --gateway http://127.0.0.1:PORT/send "
            "or use test mode without --send"
        )
    return send_via_gateway(gateway, channel, clean_text, opener=opener)
