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
  logs, memory, security history, the continuity kit, baselines, security state,
  honey files, hub keys and tokens are set to `0600`. Windows uses the account's
  ACLs; the POSIX chmod calls are best-effort there.
- **Reviewable code.** The runtime uses only the Python standard library and
  does not hide network calls behind a dependency.

## Known limits

- **Fleet is cleartext HTTP.** Fleet peers authenticate with a shared bearer
  token, but model prompts and answers are not encrypted in transit. Use it only
  on a trusted private LAN. Do not port-forward it or expose it to an untrusted
  network. The token proves possession; it does not provide confidentiality.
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
- **The security review is a checklist.** It cannot see a secret computed at
  runtime, and `security watch` observes this machine's connection table, not
  other devices or a phone tap.
- **Key rotation is local and bounded.** `offgrid security rotate` replaces
  local hub keys and sync/fleet tokens, clears local trusted links, queues and
  paired devices/codes, arms decoy credentials and clears lockdown. It cannot
  erase copies already taken, change a friend's device, or make an old secret
  unreadable to someone who already has it. Friends must re-link with fresh
  invites. Running hub, sync, fleet and pairing servers load the new keys and
  tokens automatically without a restart; start again only a server that had
  stopped.
- **Pairing is local network only and unencrypted.** `offgrid home pair serve`
  starts a LAN HTTP server with a self-contained phone browser page, off until
  the local operator starts it. A one-time pairing code (expiring, usable once)
  exchanges for a device bearer token. The page can read a snapshot of local
  alerts and unread notices and send dictation to a local inbox; it has no
  remote shell, settings change, delete or control. There is no native phone
  app and no encrypted transport, so use it only on a trusted private LAN and
  never port-forward it. Revoke a lost device with `offgrid home pair revoke
  ID`; key rotation clears all paired devices and pending codes. Security
  lockdown makes the pairing API fail closed (`503`) and stops the `serve`
  loop.
- **Shared clip downloads to paired devices are opt-in at three gates.** The
  pairing server needs `--share-footage`, system sharing must be on with
  `offgrid home sharing on`, and each incident must be marked okay to share.
  A paired device still needs its bearer token. This is LAN only, uses HTTP,
  and is not a public feed.
- **Camera motion is local frame-change detection, not recognition.** `offgrid
  home camera check` and `watch` use a locally installed `ffmpeg` and a local
  camera device, keep frames and clips on the machine, and record incidents in
  the local evidence ledger. They do not identify people, animals, objects or
  threats, do not upload or stream video, and do not control a camera, light or
  drone. Capture runs only when the operator starts it and has time, event,
  failure and lockdown stop conditions. It is not field-tested on real camera
  hardware in this build.
- **Voice call is opt-in and local only.** `offgrid voice call` is off until
  enabled with `--enable-voice`, `voice_call: true` in config or
  `OFFGRID_VOICE_CALL=1`. The deterministic simulated backend uses scripted
  text with no microphone and no network; real microphone capture needs local
  hardware and speech-to-text and is not validated in this build. Calls record
  the wake phrase, dictated text, replies and result metadata in
  `.offgrid/voice/calls.jsonl` (mode 0600, folder 0700), so treat that file as
  private. Dictated tasks follow the same agent command policy (`ask` is the
  default; `--no-shell` refuses shell commands; `--auto` allows non-dangerous
  commands). No remote user, friend hub or paired device can start, listen to
  or join a voice call, and no audio or transcript leaves the machine.
- **Decoys are tripwires, not guarantees.** The honey files look valid, and only
  their digests are stored in state, but an attacker who already has your user
  account can read what your user can read and can delete the tripwires. A
  decoy hit blocks the source for 24 hours, locks inbound services shut and
  rotates keys; it does not prove who the intruder is.
- **No secure deletion and no retaliation.** Rotation and lockdown do not
  securely erase old files, and OffGrid does not attack back, control remote
  hosts or report to third parties. It blocks, locks, revokes, rotates, notifies
  locally and records incidents. A local operator can unlock with
  `offgrid security unlock` after checking the machine.

## Key rotation, decoys and lockdown

`offgrid security rotate` (or `offgrid home menu` option 16) is the one-action
local reset. It generates a new hub identity, replaces the sync and fleet
tokens, clears hub peers, invites, channels, inbox, alerts, outbox and stored
fleet peer tokens, revokes paired phone/laptop devices and pending pairing
codes, refreshes decoy credentials, and clears lockdown. Running hub, sync,
fleet and pairing servers notice the security generation change and load the
current keys and tokens without a restart. Use
`--backup-key PATH` to rotate that backup signing key too; existing backups
must be re-signed. `offgrid security status` reports the key generation,
lockdown state, active blocks, decoy counts and recent incidents without
printing secrets.

Decoy credentials are stored in `.offgrid/security/honey/` (mode `0600`) and
recorded in `.offgrid/security/state.json` by digest only. A decoy token used
against hub, sync or fleet, a decoy hub envelope, or the decoy backup key
supplied to `protect` trips the guard: the source is blocked for 24 hours,
lockdown fails inbound services closed (`503`), running `hub serve`, `sync
serve`, `fleet serve` and `home pair serve` loops stop at their next check, an
incident and local notice are recorded, and keys rotate again. `offgrid security
lockdown` sets the gate manually; `unlock` clears it; `unblock IP|all` clears
blocks. A corrupt
state file also fails closed. Response is local-only: block, lock, revoke,
rotate, notify and record evidence. No remote attack, retaliation or
third-party report is implemented.

## Reproducible checks

```console
python3 -m unittest discover -s tests -t .
python3 -m offgrid demo --no-color
python3 -m offgrid security review
```

For a release, follow [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md).
