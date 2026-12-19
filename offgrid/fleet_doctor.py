"""One diagnostic pass for a LAN peer: firewall, token, model, and a tiny chat.

The doctor is read-only for the registry.  It never prints or stores a peer
token: details explain what failed, while the credential stays on this machine.
Results use a small JSON-safe structure so the CLI, Studio, or a log viewer can
show the same checks.
"""

from __future__ import annotations

import json
import math
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .config import Config, load_config
from .fleet import MAX_BODY, Fleet, FleetError, Peer, is_lan_url
from .lan_http import pinned_http_opener, resolve_lan_url

SMALL_CHAT_PROMPT = "Reply with OK"
MAX_DETAIL_CHARS = 300
MAX_REPLY_CHARS = 80


def _check(
    check_id: str,
    ok: bool,
    detail: str,
    *,
    skipped: bool = False,
    hint: str = "",
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": check_id,
        "ok": bool(ok),
        "skipped": bool(skipped),
        "detail": str(detail)[:MAX_DETAIL_CHARS],
    }
    if hint:
        item["hint"] = str(hint)[:500]
    return item


def _timeout(value: Any, default: float = 10.0) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(seconds):
        return default
    return max(0.05, seconds)


def _peers_from(source: Any) -> List[Peer]:
    if source is None:
        return []
    if isinstance(source, Fleet) or hasattr(source, "peers"):
        items = getattr(source, "peers", [])
    elif isinstance(source, dict):
        items = source.get("peers", [])
    else:
        items = source
    if not isinstance(items, (list, tuple)):
        try:
            items = list(items)
        except TypeError:
            return []
    peers: List[Peer] = []
    for item in items:
        if isinstance(item, Peer):
            peers.append(item)
        elif isinstance(item, dict):
            try:
                peers.append(Peer.from_dict(item))
            except FleetError:
                continue
        elif hasattr(item, "url") and hasattr(item, "name"):
            peers.append(item)
    return peers


def _peer_url(value: str) -> Tuple[str, int]:
    parsed = urllib.parse.urlparse(value)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.hostname or value, int(port)


def _classify_transport(exc: BaseException, url: str, timeout: float) -> Tuple[str, str]:
    """Return ``(detail, hint)`` for a failed peer connection."""
    try:
        _host, port = _peer_url(url)
    except ValueError:
        port = 0
    reason: Any = exc
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
    text = f"{reason} {exc}".lower()
    if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in text or "timeout" in text:
        return (
            f"timed out after {timeout:g}s",
            f"check the firewall on the PC: allow TCP {port} on private networks, "
            "and make sure the PC is awake on the same Wi-Fi or LAN",
        )
    if isinstance(reason, ConnectionRefusedError) or "refused" in text:
        return (
            "connection refused",
            f"start `offgrid fleet serve` on the PC and check port {port}",
        )
    if (
        isinstance(reason, socket.gaierror)
        or "getaddrinfo" in text
        or "name or service not known" in text
        or "nodename nor servname" in text
        or "name resolution" in text
    ):
        return (
            "host name did not resolve",
            "use the PC's LAN IP address instead of its name, or check the local network",
        )
    if "network is unreachable" in text or "unreachable" in text or "no route" in text:
        return (
            "network unreachable",
            "check that both devices are on the same private Wi-Fi or LAN",
        )
    return (
        "could not connect",
        f"check that `offgrid fleet serve` runs on the PC and that its firewall "
        f"allows TCP {port} on private networks",
    )


def _read_response(response: Any) -> Tuple[int, bytes]:
    status = getattr(response, "status", None)
    if status is None:
        status = getattr(response, "code", None)
    if status is None and hasattr(response, "getcode"):
        status = response.getcode()
    if status is None:
        status = 200
    raw = response.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise FleetError("peer response was too large")
    return int(status or 200), raw


def _http_json(
    method: str,
    url: str,
    *,
    payload: Optional[Dict[str, Any]] = None,
    token: str = "",
    timeout: float = 10.0,
    opener: Any = None,
) -> Tuple[Optional[int], Any, Optional[BaseException]]:
    """Open one peer request and decode JSON.

    Returns ``(status, data, error)``.  HTTP error statuses are returned as a
    status with no data so callers can tell a token refusal from a dead host.
    """
    headers = {"Accept": "application/json"}
    data = None
    if method == "POST":
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    if opener is not None:
        client = opener
    else:
        target = resolve_lan_url(url)
        if target is None:
            return None, None, FleetError(
                "peer URL does not resolve to a private local network address"
            )
        client = pinned_http_opener(target)
    try:
        with client.open(request, timeout=timeout) as response:
            status, raw = _read_response(response)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            raw = exc.read(MAX_BODY + 1)
        except Exception:
            raw = b""
        finally:
            try:
                exc.close()
            except Exception:
                pass
        detail = raw.decode("utf-8", errors="replace").strip()[:MAX_DETAIL_CHARS]
        return status, detail, None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ValueError, FleetError) as exc:
        return None, None, exc
    except Exception as exc:  # injected transport errors must not crash the doctor
        return None, None, exc
    try:
        text = raw.decode("utf-8", errors="replace").strip()
        return status, json.loads(text) if text else None, None
    except (UnicodeError, ValueError) as exc:
        return status, raw[:MAX_DETAIL_CHARS].decode("utf-8", errors="replace"), exc


def _info_check(
    peer: Peer,
    timeout: float,
    opener: Any,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], bool]:
    """Check reachability and return the peer info document when it is usable."""
    if not is_lan_url(peer.url):
        check = _check(
            "reachability",
            False,
            "not checked because the URL is not a private LAN address",
            skipped=True,
        )
        return check, None, False
    url = f"{peer.url}/fleet/info"
    status, data, error = _http_json(
        "GET", url, token=peer.token, timeout=timeout, opener=opener
    )
    if status is None:
        detail, hint = _classify_transport(error or FleetError("no answer"), peer.url, timeout)
        check = _check("reachability", False, detail, hint=hint)
        return check, None, False
    if status in (401, 403):
        hint = (
            "check the peer's token and reverse-proxy settings; "
            "`/fleet/info` normally needs no token"
        )
        check = _check(
            "reachability",
            True,
            f"peer answers /fleet/info, but returned HTTP {status}",
            hint=hint,
        )
        check["auth_status"] = status
        return check, None, False
    if status != 200:
        hint = "check that `offgrid fleet serve` is running on this port and version"
        check = _check(
            "reachability",
            False,
            f"peer answered HTTP {status} for /fleet/info",
            hint=hint,
        )
        return check, None, False
    if error is not None or not isinstance(data, dict):
        check = _check(
            "reachability",
            False,
            "peer answered, but /fleet/info was not a valid OffGrid JSON document",
            hint="check that this URL points to `offgrid fleet serve` on the LAN",
        )
        return check, None, False
    if data.get("offgrid") != 1:
        check = _check(
            "reachability",
            False,
            "peer answered, but it is not an OffGrid fleet server (missing offgrid=1)",
            hint="check that this URL points to `offgrid fleet serve` on the LAN",
        )
        return check, None, False
    check = _check("reachability", True, "peer answers /fleet/info")
    return check, data, True


def _post_chat(
    post: Any,
    url: str,
    payload: Dict[str, Any],
    token: str,
    timeout: float,
    opener: Any,
) -> Tuple[Optional[int], Any, Optional[BaseException]]:
    """Call `/fleet/v1/chat/completions` through an injected or real transport."""
    if post is None:
        return _http_json(
            "POST",
            url,
            payload=payload,
            token=token,
            timeout=timeout,
            opener=opener,
        )
    try:
        result = post(url, payload, token=token, timeout=timeout)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        finally:
            try:
                exc.close()
            except Exception:
                pass
        return status, detail, None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, ValueError) as exc:
        return None, None, exc
    except FleetError as exc:
        match = re.search(r"HTTP\s+(\d{3})", str(exc))
        if match:
            return int(match.group(1)), str(exc), None
        return None, None, exc
    except Exception as exc:  # injected transport errors must not crash the doctor
        return None, None, exc
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], int):
        return int(result[0]), result[1], None
    if isinstance(result, dict):
        return 200, result, None
    return 200, result, ValueError("peer returned an invalid chat answer")


def _reply_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict)
        )
    if not isinstance(content, str):
        return ""
    return " ".join(content.split())


def _scrub_text(text: str, secrets: Sequence[str]) -> str:
    cleaned = str(text)
    for secret in secrets:
        if len(secret) >= 3:
            cleaned = cleaned.replace(secret, "[hidden]")
    return cleaned


def _scrub(value: Any, secrets: Sequence[str]) -> Any:
    if isinstance(value, str):
        return _scrub_text(value, secrets)
    if isinstance(value, list):
        return [_scrub(item, secrets) for item in value]
    if isinstance(value, dict):
        return {
            _scrub_text(str(key), secrets): _scrub(item, secrets)
            for key, item in value.items()
        }
    return value


def _token_and_chat_checks(
    peer: Peer,
    *,
    small_chat: bool,
    timeout: float,
    opener: Any,
    post: Any,
) -> List[Dict[str, Any]]:
    if not small_chat:
        return [
            _check(
                "token",
                True,
                "not checked because the small chat is disabled",
                skipped=True,
            ),
            _check(
                "chat",
                True,
                "small chat skipped (disabled)",
                skipped=True,
            ),
        ]
    url = f"{peer.url}/fleet/v1/chat/completions"
    payload: Dict[str, Any] = {
        "messages": [{"role": "user", "content": SMALL_CHAT_PROMPT}],
        "max_tokens": 8,
        "temperature": 0,
        "stream": False,
    }
    status, data, error = _post_chat(post, url, payload, peer.token, timeout, opener)
    if status is None:
        detail, hint = _classify_transport(error or FleetError("no answer"), peer.url, timeout)
        return [
            _check(
                "token",
                True,
                "not checked because the small chat request did not complete",
                skipped=True,
            ),
            _check(
                "chat",
                False,
                f"small chat failed: {detail}",
                hint=hint,
            ),
        ]
    if status in (401, 403):
        hint = (
            "copy the same fleet token to both machines: run `offgrid fleet add` "
            "with the token, or compare `.offgrid/fleet-token` on the PC"
        )
        return [
            _check(
                "token",
                False,
                f"the peer refused the token (HTTP {status})",
                hint=hint,
            ),
            _check(
                "chat",
                False,
                "not run because the peer refused the token",
                skipped=True,
                hint=hint,
            ),
        ]
    if status != 200:
        body = ""
        if isinstance(data, dict):
            body = str(data.get("error") or data.get("detail") or "")
        elif isinstance(data, str):
            body = data
        body = " ".join(body.split())[:120]
        detail = f"peer answered HTTP {status}"
        if body:
            detail += f": {body}"
        hint = (
            "check that the PC's local model server is running and the peer has a "
            "model loaded"
        )
        return [
            _check("token", True, "accepted (peer did not refuse the token)"),
            _check("chat", False, f"small chat failed: {detail}", hint=hint),
        ]
    if isinstance(data, str):
        return [
            _check("token", True, "accepted (peer returned HTTP 200)"),
            _check(
                "chat",
                False,
                "peer returned HTTP 200 with a non-JSON answer",
                hint="check that this URL points to `offgrid fleet serve`",
            ),
        ]
    reply = _reply_text(data)
    if not reply:
        if isinstance(data, dict) and data.get("choices") == []:
            detail = "peer returned no choices"
        else:
            detail = "peer returned an empty or malformed reply"
        return [
            _check("token", True, "accepted (peer returned HTTP 200)"),
            _check(
                "chat",
                False,
                f"small chat failed: {detail}",
                hint="check that the PC's model server has a working model loaded",
            ),
        ]
    shown = reply[:MAX_REPLY_CHARS]
    if len(reply) > MAX_REPLY_CHARS:
        shown += "..."
    return [
        _check("token", True, "accepted"),
        _check("chat", True, f"small chat answered: {shown}"),
    ]


def _doctor_peer(
    peer: Peer,
    *,
    small_chat: bool,
    timeout: float,
    opener: Any,
    post: Any,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    address_ok = bool(peer.url) and is_lan_url(peer.url)
    if address_ok:
        checks.append(_check("address", True, "private LAN address"))
    else:
        checks.append(
            _check(
                "address",
                False,
                "URL is not a private LAN address",
                hint="use a 192.168.x.x, 10.x.x.x, or .local address; fleet never uses public peers",
            )
        )

    info_ok = False
    info: Optional[Dict[str, Any]] = None
    if address_ok:
        reachability, info, info_ok = _info_check(peer, timeout, opener)
        checks.append(reachability)
    else:
        checks.append(
            _check(
                "reachability",
                False,
                "not checked because the URL is not a private LAN address",
                skipped=True,
            )
        )

    if not info_ok:
        auth_status = reachability.get("auth_status")
        if auth_status in (401, 403):
            hint = (
                "copy the same fleet token to both machines: run `offgrid fleet add` "
                "with the token, or compare `.offgrid/fleet-token` on the PC"
            )
            checks.append(
                _check(
                    "token",
                    False,
                    f"the peer refused the token (HTTP {auth_status})",
                    hint=hint,
                )
            )
            checks.append(
                _check(
                    "model",
                    False,
                    "not checked because the peer refused the token",
                    skipped=True,
                )
            )
            checks.append(
                _check(
                    "chat",
                    False,
                    "not run because the peer refused the token",
                    skipped=True,
                    hint=hint,
                )
            )
        else:
            checks.append(
                _check(
                    "token",
                    False,
                    "not checked because the peer did not answer",
                    skipped=True,
                )
            )
            checks.append(
                _check(
                    "model",
                    False,
                    "not checked because the peer did not answer",
                    skipped=True,
                )
            )
            checks.append(
                _check(
                    "chat",
                    False,
                    "not checked because the peer did not answer",
                    skipped=True,
                )
            )
    else:
        models = info.get("models") if "models" in info else list(peer.models)
        if not isinstance(models, (list, tuple)):
            models = []
        names = [str(item) for item in models if str(item).strip()]
        if names:
            checks.append(_check("model", True, "loaded model(s): " + ", ".join(names[:6])))
        else:
            checks.append(
                _check(
                    "model",
                    False,
                    "peer reports no loaded model",
                    hint="load a model on the PC and restart `offgrid fleet serve`",
                )
            )
        checks.extend(
            _token_and_chat_checks(
                peer,
                small_chat=small_chat,
                timeout=timeout,
                opener=opener,
                post=post,
            )
        )

    hints: List[str] = []
    for check in checks:
        hint = check.get("hint")
        if hint and hint not in hints:
            hints.append(str(hint))
    healthy = all(
        bool(check.get("ok")) for check in checks if not check.get("skipped")
    ) and all(bool(check.get("ok")) for check in checks)
    return {
        "name": peer.name,
        "url": peer.url,
        "ok": healthy,
        "checks": checks,
        "hints": hints,
    }


def run_fleet_doctor(
    config: Any,
    fleet_or_peers: Any,
    *,
    small_chat: bool = True,
    timeout: float = 10.0,
    opener: Any = None,
    post: Any = None,
) -> Dict[str, Any]:
    """Run local fleet checks and one diagnostic pass for every peer.

    ``fleet_or_peers`` may be a :class:`Fleet`, a list of :class:`Peer`, or a
    list of peer dictionaries.  ``opener`` and ``post`` let tests and callers
    replace network access without changing the checks.  The returned report
    never contains a peer token or model API key.
    """
    if not isinstance(config, Config):
        workspace = Path(config).expanduser() if config is not None else Path.cwd()
        config = load_config(workspace)
        config.workspace = str(workspace)
    peers = _peers_from(fleet_or_peers)
    seconds = _timeout(timeout)
    enabled = bool(getattr(config, "fleet", False))

    checks: List[Dict[str, Any]] = []
    if enabled:
        checks.append(_check("fleet_enabled", True, "fleet routing is on"))
    else:
        checks.append(
            _check(
                "fleet_enabled",
                False,
                "fleet routing is off",
                hint="turn on fleet with `--fleet` or set `fleet: true` in the config",
            )
        )
    if peers:
        checks.append(
            _check("registry", True, f"{len(peers)} peer(s) registered")
        )
    else:
        checks.append(
            _check(
                "registry",
                False,
                "no peers registered",
                hint="run `offgrid fleet scan` or `offgrid fleet add NAME URL TOKEN`",
            )
        )

    peer_reports = [
        _doctor_peer(
            peer,
            small_chat=bool(small_chat),
            timeout=seconds,
            opener=opener,
            post=post,
        )
        for peer in peers
    ]
    failures = sum(
        1
        for check in checks
        if not check.get("ok") and not check.get("skipped")
    )
    for peer in peer_reports:
        failures += sum(
            1
            for check in peer.get("checks", [])
            if not check.get("ok") and not check.get("skipped")
        )
    ok = failures == 0 and all(peer["ok"] for peer in peer_reports)
    summary = "all checks passed" if ok else f"{failures} check(s) failed"
    report: Dict[str, Any] = {
        "ok": ok,
        "summary": summary,
        "peer_count": len(peers),
        "checks": checks,
        "peers": peer_reports,
    }
    secrets = [str(peer.token) for peer in peers if peer.token]
    fleet_token = str(getattr(config, "fleet_token", "") or "")
    if fleet_token:
        secrets.append(fleet_token)
    api_key = str(getattr(config, "api_key", "") or "")
    if api_key:
        secrets.append(api_key)
    return _scrub(report, secrets)


def format_report(report: Dict[str, Any], ui: Any = None) -> str:
    """Turn a doctor report into short human lines without secrets."""
    del ui  # Kept for callers that pass their UI object; this returns plain text.
    lines: List[str] = []
    state = "OK" if report.get("ok") else "FAIL"
    summary = str(report.get("summary") or "")
    lines.append(f"Fleet doctor: {state}" + (f" - {summary}" if summary else ""))
    for check in report.get("checks", []):
        lines.append(_format_check(check, 2))
    peers = report.get("peers", [])
    if not peers:
        lines.append("  no peers to check")
    for peer in peers:
        state = "ok" if peer.get("ok") else "FAIL"
        lines.append(
            f"  [{state}] {peer.get('name', 'peer')}  {peer.get('url', '')}"
        )
        for check in peer.get("checks", []):
            lines.append(_format_check(check, 4))
        for hint in peer.get("hints", []):
            lines.append(f"      hint: {hint}")
    return "\n".join(lines)


def _format_check(check: Dict[str, Any], indent: int) -> str:
    if check.get("skipped"):
        mark = "skip"
    else:
        mark = "ok" if check.get("ok") else "FAIL"
    text = f"{' ' * indent}[{mark}] {check.get('id', 'check')}: {check.get('detail', '')}"
    hint = check.get("hint")
    if hint and not check.get("skipped"):
        text += f"\n{' ' * (indent + 2)}hint: {hint}"
    return text
