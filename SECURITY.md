# Security

OffGrid is local-first software for running coding agents against a model on
your own machine. This document describes what it protects, what it does not,
and how to report a problem.

## Reporting a vulnerability

Please use GitHub's private **Security → Report a vulnerability** flow on the
project repository. Do not open a public issue that includes an exploit, a
credential, or another person's data. Include the version, platform, a minimal
reproduction, and what an attacker gains.

There is no bug bounty and no guaranteed response time. Good-faith reports are
welcome.

## Threat model

OffGrid is designed around these boundaries:

- **No telemetry and no accounts.** The code has no analytics, update check, or
  central service. Network connections are opt-in: the model endpoint you
  configure, optional library/model downloads when you explicitly run a builder,
  fleet or public-council calls, and explicit `offgrid sync` peers.
- **Loopback by default.** A non-local model endpoint is refused unless
  `--allow-remote` or the corresponding configuration is set. Public council
  members require `--council-public`.
- **Workspace confinement.** File tools resolve paths against the workspace and
  refuse paths outside it, including symlink escapes.
- **Command policy.** `ask` is the default; `deny` removes the shell; `auto`
  still refuses destructive commands and asks for approval on elevated or
  irreversible ones.
- **Local state is private.** On POSIX, `.offgrid` is set to `0700` and session
  logs, memory, security history, runtime immune evidence, the continuity kit,
  baselines, and the sync token are set to `0600`. On Windows, `.offgrid` state
  folders get an owner-only DACL rebuilt with the Windows security APIs
  (`GetNamedSecurityInfoW` and `SetNamedSecurityInfoW`) where the filesystem
  supports ACLs, and child files inherit it; the Command Center security
  check verifies the ACL or reports that it could not be verified. Filesystems without ACLs,
  such as FAT or exFAT, cannot enforce this.
- **Studio sessions are explicit.** A keyed Studio asks for its access key on a
  local sign-in page; the CLI can read that key from a private file. The key is
  never put in a URL. The browser receives a separate random HttpOnly, SameSite
  cookie, not the key itself. Sessions are process-local, so restarting Studio
  signs everyone out; they expire after 30 minutes idle and 8 hours maximum,
  **Log out** revokes the current session, and failed sign-ins are limited to
  five per minute per client address. Loopback Studio without a key stays open;
  a non-loopback bind still requires a key. API clients can authenticate with
  `Authorization: Bearer` instead of a browser session.
- **Phone access is a narrow, explicit local gateway.** It starts only when you
  show a pairing code, accepts private/link-local clients only, uses a one-time
  expiring code and an HttpOnly session cookie, and exposes home status plus an
  allowlist of lights, fans and simple switches. It never forwards the Studio
  API, access key or Home Assistant token. Sessions are stored as SHA-256 hashes
  in `.offgrid/phone-sessions.json` (mode `0600` where supported).
- **Runtime immunity.** Studio, phone, fleet, sync and first-run setup report
  request metadata to a per-workspace sentinel. It records vulnerability probes,
  authentication failures, cross-origin attempts and request-rate spikes in
  `.offgrid/immune` (private files, `0600` where supported), builds salted
  repeat-offender profiles, raises alerts, and contains hostile non-loopback
  sources with an application-layer `429` and an escalating, expiring block.
  Loopback is never auto-blocked, so an attack cannot lock the owner out. Read
  or administer it with `offgrid security sentinel` (`--block`, `--unblock`,
  `--export`). This is containment on this machine, never retaliation.
- **Reviewable code.** The runtime uses only the Python standard library and
  does not hide network calls behind a dependency.

## Known limits

- **Fleet is cleartext HTTP.** Fleet peers authenticate with a shared bearer
  token, but model prompts and answers are not encrypted in transit. Use it only
  on a trusted private LAN. Do not port-forward it or expose it to an untrusted
  network. The token proves possession; it does not provide confidentiality.
- **Keyed Studio is cleartext HTTP on the LAN.** The access key and the
  HttpOnly session cookie protect the control surface, but they do not encrypt
  traffic. Use a trusted private network, do not forward the Studio port, and
  stop Studio when you no longer need it. The Termux phone hub uses this keyed
  Studio; `scripts/termux_hub.sh` creates the private key, binds to the LAN and
  requests a wake lock, but it does not add transport encryption. Its optional
  charge-switch commands are trusted local configuration, saved in a mode-0600
  config file; a command can cut charger power, so protect that file and do not
  put untrusted text in it. `--status` never prints the command text.
- **Phone access is cleartext HTTP on the LAN.** The pairing code and session
  cookie protect the small phone API, but they do not encrypt traffic. Use a
  trusted Wi-Fi network, do not forward the phone port, and stop phone access
  when you no longer need it. A plain HTTP LAN origin can usually be added to a
  phone's Home Screen, but browsers reserve the full install prompt for HTTPS.
- **Sync is explicit and quarantined.** `offgrid sync` shares accepted learning
  notes only; incoming notes are pending and cannot reach a prompt until a local
  human accepts them. Peers need a shared bearer token. Public peers require
  HTTPS from the client, but the built-in server speaks HTTP: terminate TLS in a
  reverse proxy before exposing it to the internet. Plain HTTP to a non-loopback
  peer is refused unless `--allow-http` / `sync_allow_http` is set explicitly.
  The token authenticates a peer; it does not encrypt traffic.
- **A local model is not a security boundary.** Prompt injection in a file, a
  tool result, or a repository can influence the model. The deterministic
  command policy and path checks are the enforcement; model output is untrusted.
- **Backups are authenticated, not identity-signed.** `protect --backup` writes
  SHA-256 hashes. With `--sign-key`, it adds an HMAC-SHA256 signature. Anyone
  who has the key can re-sign an altered manifest, so keep the key off the
  backup drive. A path cannot prove the drive is physically off the machine.
- **Model downloads are checked when a hash is known.** The bundled 3B, 7B, 14B,
  and 35B GGUF files have pinned SHA-256 hashes and are deleted on mismatch.
  The portable Python and llama.cpp archives are fetched over HTTPS from their
  release pages but are not pinned to a hash by this project; verify those
  upstream artifacts if that matters to your threat model.
- **No secure deletion.** Encrypting a chosen file or folder does not erase its
  plaintext. Full-disk encryption is an OS operation.
- **Runtime immunity is application-layer, not a firewall.** It sees requests
  after TCP reaches OffGrid, so it cannot stop packet floods, on-path traffic,
  or attacks on other services. Blocks can affect a shared NAT address; remove
  one with `offgrid security sentinel --unblock IP`. Evidence is capped at 5,000
  events, 1,000 alerts and 500 offender profiles, with profiles older than 90
  days pruned; it is local and is not uploaded anywhere. The sentinel contains
  and alerts; it never scans back, retaliates or runs a remote counter-operation.
  Behind a reverse proxy the sentinel sees the proxy's address, not the
  original client; enforce authentication and rate limits at the proxy.
- **The security review is a checklist.** It cannot see a secret computed at
  runtime, and `security watch` observes this machine's connection table, not
  other devices or a phone tap.
- **A paired phone is a trusted local device.** Anyone holding a paired phone
  can read the selected home status and operate the enabled safe controls until
  the session expires or you choose **Stop phone access**. Keep the phone's
  screen lock on and revoke access if it is lost.

## Reproducible checks

```console
python3 -m unittest discover -s tests -t .
python3 scripts/private_data_guard.py
python3 -m offgrid demo --no-color
python3 -m offgrid security review
```

For a release, follow [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md).
