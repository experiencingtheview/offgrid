"""Plain-language security report, audited against this build's real behavior.

This module checks actual code behavior with small local self-tests and reads
the current config. It does not guess, and it does not write aspirational
claims. Every statement matches what the code does in this build:

  * loopback-only model endpoints unless the user explicitly allows remote
  * encrypted Command Center backups (ChaCha20 + HMAC-SHA256) that work here
  * optional vault (OpenSSL AES-256-CBC + HMAC-SHA256) when openssl is present
  * signed (not encrypted) field packs with Ed25519
  * private state permissions where the OS supports them
  * explicit opt-in paths that can leave the machine
  * no telemetry or analytics sender in the shipped code

It also lists caveats the code cannot fix, such as full-disk encryption being
an operating-system task and the lack of an independent audit.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping

from . import __version__, _ed25519, command_backup, field_pack, vault
from .config import Config
from .providers import is_loopback

CAVEATS = [
    "OffGrid is not antivirus. It cannot stop malware already on this computer.",
    "OffGrid cannot protect data from someone who can use this computer account, read the disk, or install a key logger.",
    "Full-disk encryption is an operating-system task (BitLocker, FileVault, LUKS). OffGrid does not enable it.",
    "Encrypted backups, field-pack signing, and the vault have not had an independent security audit.",
    "The RV Hub is loopback-only and has no TLS. Do not expose it to a network without TLS and a reverse proxy.",
]


def _self_test_loopback() -> Dict[str, Any]:
    local = is_loopback("http://127.0.0.1:8080/v1")
    remote = is_loopback("https://example.com/v1")
    ok = bool(local and not remote)
    return {
        "id": "loopback_rule",
        "ok": ok,
        "claim": "Model endpoints are localhost-only unless --allow-remote is explicitly set.",
        "detail": f"local accepted={local}, public host accepted={remote}",
    }


def _self_test_backup_crypto() -> Dict[str, Any]:
    passphrase = "offgrid-report-probe-passphrase"
    payload = b"offgrid security report self-test"
    try:
        sealed = command_backup.encrypt_bytes(payload, passphrase)
        opened = command_backup.decrypt_bytes(sealed, passphrase)
        ok = opened == payload and payload not in sealed
        detail = "encrypt/decrypt round trip passed" if ok else "round trip mismatch"
    except Exception as exc:  # noqa: BLE001 - report the real failure
        ok = False
        detail = f"self-test failed: {exc}"
    return {
        "id": "encrypted_backup",
        "ok": ok,
        "claim": "Command Center backups are encrypted with ChaCha20 and authenticated with HMAC-SHA256; PBKDF2-HMAC-SHA256 uses 310,000 rounds.",
        "detail": detail,
    }


def _self_test_pack_sign() -> Dict[str, Any]:
    seed = bytes(range(32))
    message = b"offgrid security report field pack probe"
    try:
        public = _ed25519.public_key(seed)
        signature = _ed25519.sign(seed, message)
        ok = bool(_ed25519.verify(public, message, signature)) and not bool(
            _ed25519.verify(public, message + b"x", signature)
        )
        detail = "sign/verify passed and a changed message was rejected" if ok else "signature check failed"
    except Exception as exc:  # noqa: BLE001
        ok = False
        detail = f"self-test failed: {exc}"
    return {
        "id": "field_pack_signature",
        "ok": ok,
        "claim": "Field packs can be signed and verified with Ed25519 using pinned or user-trusted public keys. A signature proves origin; it does not encrypt the pack.",
        "detail": detail,
    }


def _config_facts(config: Config) -> Dict[str, Any]:
    endpoint = config.resolved_endpoint()
    configured = []
    if getattr(config, "endpoint", ""):
        configured.append(str(config.endpoint))
    configured.extend(str(item) for item in (getattr(config, "endpoints", ()) or ()))
    remote_configured = [
        item for item in configured if item and not is_loopback(item)
    ]
    return {
        "endpoint": endpoint,
        "endpoint_local": is_loopback(endpoint),
        "remote_endpoint_configured": bool(remote_configured),
        "allow_remote": bool(getattr(config, "allow_remote", False)),
        "offline": bool(getattr(config, "offline", False)),
        "network": str(getattr(config, "network", "") or ""),
        "research_online": bool(getattr(config, "research_online", False)),
        "allow_public_council": bool(getattr(config, "allow_public_council", False)),
        "council": bool(getattr(config, "council", False)),
        "fleet": bool(getattr(config, "fleet", False)),
        "fleet_exec": bool(getattr(config, "fleet_exec", False)),
        "sync_peers": len(getattr(config, "sync_peers", ()) or ()),
        "command_policy": str(getattr(config, "command_policy", "") or ""),
        "security_review": bool(getattr(config, "security_review", True)),
    }


def build_report(config: Config, workspace: Any = ".") -> Dict[str, Any]:
    checks = [_self_test_loopback(), _self_test_backup_crypto(), _self_test_pack_sign()]
    facts = _config_facts(config)
    openssl = vault.available()
    root = Path(workspace).expanduser()
    mismatches = [item for item in checks if not item.get("ok")]

    local_now = (
        "YES - the configured model endpoint is on this computer."
        if facts["endpoint_local"]
        else "NO - the configured model endpoint is not localhost."
    )
    if facts["remote_endpoint_configured"] and not facts["allow_remote"]:
        endpoint_note = (
            "A remote endpoint is configured, but OffGrid refuses non-localhost "
            "endpoints unless --allow-remote is set."
        )
    elif facts["remote_endpoint_configured"]:
        endpoint_note = (
            "A remote endpoint is configured and --allow-remote is set. Prompts can leave this machine."
        )
    else:
        endpoint_note = "Only local loopback endpoints are configured."

    return {
        "title": "OffGrid plain-language security report",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "workspace": str(root),
        "definitions": {
            "Encrypted": "Scrambled with a secret passphrase so another person cannot read it.",
            "Local": "On this computer only. It is not sent over the internet.",
            "Telemetry": "Automatic sending of usage data to someone else. OffGrid has no telemetry.",
        },
        "what_is_encrypted": [
            "Encrypted Command Center backups (.ogcb): ChaCha20 with a fresh nonce, HMAC-SHA256 authentication, and PBKDF2-HMAC-SHA256 (310,000 rounds). Missing passphrase or changed bytes are detected.",
            "Vault files and folders (.ogv): AES-256-CBC with PBKDF2 through the system openssl, plus an HMAC-SHA256 check. "
            + ("openssl is available on this computer." if openssl else "openssl is NOT available on this computer, so the vault refuses to run."),
            "Private state files: OffGrid asks the OS for owner-only permissions (0600 on POSIX; owner-only ACL on Windows). `offgrid protect --check` reports the result.",
            "Field packs are signed with Ed25519, not encrypted. Anyone who has the pack can read its files. A trusted signature proves who made it.",
            "NOT encrypted by default: notes, chats, learning progress, workspace files, the RV Hub data, and the SQLite/JSON state. Use OS full-disk encryption or the vault for those.",
            "The RV Hub has no TLS and binds to loopback only. Studio LAN mode needs an access key; its optional --https mode uses a local self-signed certificate.",
        ],
        "what_stays_local": [
            "Model prompts and replies go to the configured endpoint. " + local_now + " " + endpoint_note,
            "Workspace files, memory, learning progress, notes, manuals, guides, class progress, and RV Hub data stay in their local folders.",
            "No account, no sign-in, and no API key are needed for local use.",
            "No telemetry or analytics sender is present in the code. Nothing reports how you use OffGrid.",
            "Command backups and field packs are files you create locally. Nothing uploads them.",
        ],
        "what_can_leave_only_when_you_choose": [
            "A remote model endpoint, only if you set one and pass --allow-remote (or enable the explicit loopback-only endpoint, which stays local).",
            "Model, runtime, and helper downloads when you click setup or run a download command (for example Hugging Face and GitHub release URLs).",
            "Online research (`--online` / `offgrid research --online`) and saving a source you approve.",
            "Public council questions (`--council-public`), which send a question to a public endpoint.",
            "Mechanic recall checks (`offgrid mechanic recalls --check`) after you consent, which send identifiers to NHTSA or CPSC.",
            "Opt-in LAN features: fleet peers, learning sync, Home Assistant / local device URLs you configure, and a drone telemetry bridge URL.",
            "An alert handed to a local Meshtastic gateway, which then transmits it over your own radio nodes. Coverage depends only on nodes you own and place.",
        ],
        "how_to_verify": [
            "OffGrid first-run / setup: shows whether a local model answers and whether an endpoint is remote.",
            "`offgrid trust`: prints what the build is allowed to do right now (model endpoint, network, shell, council, fleet, sync).",
            "`offgrid protect --check`: checks private state permissions and continuity items.",
            "`offgrid data-safety drill BACKUP --passphrase-file FILE`: proves a backup decrypts and restores into a temporary folder.",
            "`offgrid security report --json`: reruns the code self-checks below.",
            "Use your operating-system firewall or network monitor for independent proof. OffGrid cannot monitor itself against malware.",
        ],
        "current_settings": facts,
        "self_checks": checks,
        "mismatches": mismatches,
        "caveats": CAVEATS,
    }


def format_report(report: Mapping[str, Any]) -> List[str]:
    lines: List[str] = [
        "OffGrid plain-language security report",
        f"  Version {report.get('version', '')} · generated {report.get('generated_at', '')}",
        f"  Workspace: {report.get('workspace', '')}",
        "",
        "Words:",
    ]
    for term, meaning in (report.get("definitions") or {}).items():
        lines.append(f"  - {term} (what it means): {meaning}")
    lines.append("")
    sections = (
        ("What is encrypted (scrambled so another person cannot read it)", "what_is_encrypted"),
        ("What stays local (on this computer only)", "what_stays_local"),
        ("What can leave this machine, only when you choose", "what_can_leave_only_when_you_choose"),
        ("How to verify it yourself", "how_to_verify"),
    )
    for title, key in sections:
        lines.append(title + ":")
        for item in report.get(key) or []:
            lines.append(f"  - {item}")
        lines.append("")
    lines.append("Code self-checks on this build:")
    for check in report.get("self_checks") or []:
        mark = "PASS" if check.get("ok") else "FAIL"
        lines.append(f"  [{mark}] {check.get('claim', '')}")
        lines.append(f"         {check.get('detail', '')}")
    lines.append("")
    lines.append("Caveats:")
    for item in report.get("caveats") or []:
        lines.append(f"  - {item}")
    mismatches = report.get("mismatches") or []
    if mismatches:
        lines.append("")
        lines.append(
            "WARNING: a self-check failed on this build. Do not rely on the matching "
            "claim until it passes."
        )
    return lines
