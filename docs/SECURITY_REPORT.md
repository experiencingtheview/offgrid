# Plain-language security report

`offgrid security-report` prints a one-page report that states what is
encrypted, what stays local, what can ever leave the machine, and how to verify
it. It is written in plain words and defines its terms.

```console
offgrid security-report
offgrid security-report --output security-report.txt
offgrid security-report --json
```

## Audited against code, not aspirational

The report is built from this build's actual code and current settings. Before
printing claims, it runs three local self-checks:

1. **Loopback rule:** `127.0.0.1` is accepted as local and `example.com` is not.
2. **Encrypted backup:** a probe is encrypted and decrypted with the same
   ChaCha20/HMAC/PBKDF2 code used by Command Center backups.
3. **Field-pack signature:** a probe is signed and verified with Ed25519, and a
   changed message is rejected.

If any self-check fails, the report marks it **FAIL**, lists it under
`mismatches`, prints a warning, and the command exits 1. Do not rely on the
matching claim until it passes.

## What it states

- **Encrypted:** Command Center backups (.ogcb) use ChaCha20 with HMAC-SHA256
  and PBKDF2-HMAC-SHA256 (310,000 rounds). Vault files (.ogv) use
  OpenSSL AES-256-CBC with HMAC-SHA256 when `openssl` is available. Private
  state files get owner-only OS permissions. Field packs are **signed, not
  encrypted**.
- **Not encrypted by default:** notes, chats, learning progress, workspace
  files, RV Hub data, and JSON/SQLite state. Use OS full-disk encryption or
  the vault.
- **Stays local:** prompts and replies to the configured loopback endpoint,
  local workspace files, no account, no API key, and no telemetry sender.
  The current endpoint is reported as local or remote from the live config.
- **Leaves only on purpose:** a remote model endpoint with `--allow-remote`,
  downloads you start, online research, public council questions, mechanic
  recall checks after consent, opt-in LAN features, and a local Meshtastic
  gateway you configure for your own radio nodes.
- **Verify it yourself:** commands are listed, including `offgrid trust`,
  `offgrid protect --check`, a `data-safety` drill, and re-running the report.

## Honest caveats included in the report

- OffGrid is not antivirus and cannot stop malware already on the computer.
- It cannot protect against someone with your account, disk access, or a key
  logger.
- Full-disk encryption is an operating-system task.
- The encryption, signing, and vault code has not had an independent security
  audit.
- The RV Hub is loopback-only and has no TLS; do not expose it to a network
  without TLS and a reverse proxy.
