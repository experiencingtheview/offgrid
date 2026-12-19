# Phone hub features

This guide covers the phone hub features that go beyond the first start and
update flow. The base setup is in [TERMUX_HUB.md](TERMUX_HUB.md); recovery
steps are in [PHONE_RECOVERY.md](PHONE_RECOVERY.md); wall mode and local voice
hardware notes are in [WALL_PHONE.md](WALL_PHONE.md). The laptop Command Center
is described in [CONTROL_CENTER.md](CONTROL_CENTER.md). For a complete manual
proof run on one real Android phone, follow
[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md).

All commands run inside Termux on the phone, in the OffGrid folder unless a
step says otherwise. Keep the Studio key, backup passphrase and pairing codes
private. Do not forward the hub port from the router.

## The eleven features

| # | Feature | Main path |
| --- | --- | --- |
| 1 | Verified hub update with rollback | `sh scripts/termux_hub.sh --update ZIP` |
| 2 | Per-device pairing and session control | Studio **Hub → Devices**, pairing code on the sign-in page, `--pair`, `--devices`, `--revoke` |
| 3 | Fully local voice loop | `termux_voice_setup.sh --tts-model`, `termux_voice.sh --start`, local `/tts` WAV replies |
| 4 | Optional HTTPS | `sh scripts/termux_hub.sh --https`, certificate fingerprint printed by Studio |
| 5 | Shared chat history and memory | Studio **Hub → Chats**, `GET /v1/offgrid/history`, export and delete paths |
| 6 | Encrypted backup, restore and migration | `sh scripts/termux_hub.sh --backup FILE`, `--restore FILE`, `scripts/termux_backup.py` |
| 7 | Wall lock / quick PIN | Studio **Hub → Wall lock**, full-screen lock overlay, access-key fallback |
| 8 | Visible guard pauses and load protection | Termux pause/resume notifications, `--status` last event, one-at-a-time chat queue and cancel |
| 9 | Wake the PC peer | `offgrid fleet add ... --mac`, `offgrid fleet wake NAME`, Studio Wake button |
| 10 | Live peer reload and fleet doctor | Automatic peer reload, moved-peer lookup, `offgrid fleet --fleet doctor` |
| 11 | Read-only phone self-test and battery probe | `python3 scripts/termux_selftest.py [--json]`, `termux_battery.py defaults`, fallback lines |

## 2. Pair devices without sharing the owner key

A paired device signs in with a short one-time code. It gets its own labeled
session and can be revoked without signing out other devices.

On an owner device (one already signed in with the Studio access key), open
**Hub → Devices** and choose **Create pairing code**, or run:

```console
sh scripts/termux_hub.sh --pair "Kitchen tablet"
```

The code is shown with its expiry and a QR code when available. On the other
device, open the Studio sign-in page on the LAN address, enter the code and an
optional device label, then sign in. Codes are single use and expire after 10
minutes by default. Repeated wrong claims are rate limited.

List and manage devices without the owner key:

```console
sh scripts/termux_hub.sh --devices
sh scripts/termux_hub.sh --revoke <DEVICE_ID>
sh scripts/termux_hub.sh --revoke-all
```

The same owner tools are available as
`python3 scripts/termux_pair.py create --root <ROOT> --label "Kitchen tablet"`,
`devices`, `revoke` and `revoke-all`. State is kept privately in
`<ROOT>/.offgrid/hub-access.json`. Lists never print tokens or code hashes; only
the one-time code is printed when it is created.

Revoking one device ends only that device's paired session. It does not end
sessions signed in with the owner key and it does not change the Studio access
key. Use `sh scripts/termux_hub.sh --sign-out-all --yes` when the owner key
itself is lost.

## 3. Local spoken replies

Local wake and local speech-to-text already keep audio on the phone. The reply
voice can also stay local with the small English Piper voice:

```console
sh scripts/termux_voice_setup.sh --install --tts-model
```

`--tts-model` downloads the Piper voice and its pronunciation lexicon into the
private voice folder, checks the pinned SHA-256 of each download, and refuses a
mismatch. The download needs network once; after that, synthesis is local.

The hub starts the loopback voice helper with Studio when
`scripts/termux_voice.sh` is present. To run or check it yourself:

```console
sh scripts/termux_voice.sh --start
sh scripts/termux_voice.sh --status
sh scripts/termux_voice.sh --stop
sh scripts/termux_voice.sh --check-tts
```

`termux_voice.sh --start` runs the helper in the background with a private PID
file and log. The helper listens only on `127.0.0.1:8100`. It adds `POST /tts`
which returns a WAV audio reply and reports reply speech in `GET /health`. When
local reply speech is ready, Studio plays the local WAV. If it is not installed
or not running, Studio shows a short note and falls back to browser speech. Set
`OFFGRID_HUB_VOICE_AUTOSTART=0` (or false/no/off) to stop the hub and
Termux:Boot helper from starting it. The boot hook and watchdog restart it with
the hub when it is not paused.

An advanced setup can use a local command template with
`--tts-command` or `OFFGRID_TTS_COMMAND`; text goes to the command on stdin, and
an optional `{out}` placeholder receives a temporary WAV path. The helper
refuses any bind address except `127.0.0.1` and `localhost`.

Real speech models are checked on a computer with mocks, not on this phone.
Test the download, first spoken reply, CPU load and Android audio output on the
actual device.

## 4. Optional HTTPS for Studio

Plain HTTP is the default on the LAN. For encryption of the access key, cookie
and chat text on Wi-Fi, start the hub with HTTPS:

```console
sh scripts/termux_hub.sh --https
```

Or set `OFFGRID_HUB_HTTPS=1` (also true/yes/on). A hub started with `--https`
saves that mode in the private state folder for later starts and updates, until
you start once with `OFFGRID_HUB_HTTPS=0`.

Studio creates or reuses a private self-signed certificate under
`<ROOT>/.offgrid/studio-tls/` for the phone's private LAN address (or the value
in `OFFGRID_HUB_TLS_ADDRESS` / `--tls-address`). It prints the SHA-256
fingerprint at startup. The browser shows a certificate warning because the
certificate is local and self-signed. Compare the fingerprint printed by Studio
with the browser certificate details before you continue. Do not install the
private key anywhere else.

HTTPS also lets browsers treat the page as a secure context, which enables the
microphone, screen wake lock and installable-page features that plain LAN HTTP
blocks. Cookies are marked `Secure` in HTTPS mode. The certificate is valid only
for the phone's private LAN or loopback address; it is not for the public
internet. Do not use HTTPS as a reason to port-forward the hub.

On the desktop CLI the same option is:

```console
python3 -m offgrid studio --host 0.0.0.0 --access-key-file <KEY_FILE> --https --tls-address 192.168.1.20
```

`GET /v1/offgrid/tls` reports whether HTTPS is on and the certificate
fingerprint. The phone self-test recognises the saved HTTPS mode automatically
(and accepts `--scheme auto|http|https` when you run it directly).

## 5. Shared chat history and memory

Studio's chat history is saved on the hub so it survives a browser reset and
can be opened from another signed-in device. The hub saves each chat request
and its reply to `<ROOT>/.offgrid/studio-chats.json`; conversations are keyed by
the first user message unless the client sends a `conversation_id`. For privacy
and control, lessons and long-term memory stay in `<ROOT>/.offgrid/memory.db`.

Open **Hub → Chats** in Studio to:

- list and open saved conversations from any signed-in device;
- continue a saved conversation in the hub panel, so a chat can start on the
  phone and continue on a laptop;
- export chats and memory as one JSON file;
- delete one conversation, delete memory items, or delete all chats and memory
  after an explicit confirmation.

The API routes are authenticated with the Studio session:
`GET /v1/offgrid/history`, `GET /v1/offgrid/history/export`, and POST routes
`/v1/offgrid/history/get`, `save`, `delete`, `clear`, `delete-memory`,
`delete-all` and `import`. Delete and clear routes require `{"confirm": true}`.

Shared history is stored on the phone, not in the cloud. Without HTTPS the chat
text is still visible on the local network; use HTTPS on shared Wi-Fi. A backup
keeps chats and memory only inside the encrypted backup file.

## 6. Encrypted backup, restore and phone migration

Back up chats, settings, memory, peer list, guides, battery settings and other
small hub state into one encrypted `.ogbackup` file:

```console
sh scripts/termux_hub.sh --backup ~/storage/downloads/offgrid-hub.ogbackup
```

Or run the helper directly when the state folder is not the default:

```console
python3 scripts/termux_backup.py backup --root <ROOT> --state-dir <STATE_DIR> --out <FILE>
```

It asks for a passphrase on a hidden prompt, or reads
`OFFGRID_BACKUP_PASSWORD` / `--password-env NAME`. The passphrase is never
printed or saved. The backup uses OpenSSL through `offgrid.vault`
(AES-256-CBC with a fresh salt and an HMAC-SHA256 check). Install `openssl` in
Termux (`pkg install openssl`) if it is missing. The passphrase cannot be
recovered; a wrong passphrase or changed file is refused before any plaintext is
written.

Included: chats, memory database (copied safely), fleet peer list, guides,
settings, battery/charge settings, pairing/wall-lock state and small hub state.
Excluded: models, runtimes, logs, caches, TLS private keys, Studio access key,
session cookies/tokens, PID/pause files and large optional files. Models can be
downloaded again on the new phone.

Restore onto a new phone after installing the same OffGrid version and before
starting the hub there:

```console
sh scripts/termux_hub.sh --restore ~/storage/downloads/offgrid-hub.ogbackup
```

The hub wrapper stops a running hub, restores into the app folder and state
folder with `--replace`, and starts the hub again only if it was running before.
The direct command is:

```console
python3 scripts/termux_backup.py restore FILE.ogbackup --root <ROOT> --state-dir <STATE_DIR> --replace
```

Restore checks the frame, MAC, passphrase, manifest and every archive path
before writing. It refuses absolute paths, `..`, symlinks and special files.
Without `--replace` it refuses a non-empty destination. With `--replace` it
saves copies of the conflicting files beside them in a timestamped folder
before installing the restored files. Check the backup contents without
restoring them with `python3 scripts/termux_backup.py list FILE.ogbackup` or
`python3 scripts/termux_backup.py inspect FILE.ogbackup`.

After restoring, start the hub, check `--status`, and download the model again
if needed. Restoring over an existing phone keeps unrelated files and the old
copies printed by the command; remove those copies when you no longer need
them. Do not restore a backup from a source you do not trust even if you know
the passphrase.

## 7. Wall lock and quick PIN

Wall mode leaves the phone unlocked for anyone who picks it up. **Hub → Wall
lock** adds a quick lock screen:

1. Open **Hub → Wall lock** and set a 4 to 8 digit PIN (up to 12 digits is
   accepted; all-same weak PINs are refused).
2. Choose an auto-lock time (off, 1, 5 or 15 minutes), or select **Lock now**.
3. Enter the PIN or the Studio access key to unlock. The full-screen overlay
   hides the chat and shows a safe idle view with only the clock/status and,
   when available, a short last-chat title — never chat text.

The PIN is stored only as a salted PBKDF2-HMAC-SHA256 hash in
`<ROOT>/.offgrid/wall-lock.json`; the file is private and never returns the PIN
or hashes. Wrong PINs are rate limited with a growing wait (30 seconds, doubling
to 15 minutes); a successful unlock resets it. Changing or clearing the PIN
needs the current PIN. If you forget it, unlock with the Studio access key, then
clear or change the PIN; a forgotten owner key is handled with
`--sign-out-all --yes`.

The wall lock protects the browser UI on the wall phone. It does not end other
LAN sessions, does not encrypt the phone's storage and does not replace Android
lock screen or full-disk encryption. The backend still keeps LAN sessions valid
so a tablet or laptop does not get signed out when the wall phone locks. Use a
real device lock screen for physical security.

## 8. Visible guard pauses and chat load protection

When the battery or heat guard pauses Studio, the hub now records why and tells
you instead of only disappearing:

- A Termux notification shows **OffGrid paused**, **OffGrid resumed**, or an
  unavailable-guard warning with the battery/heat reason. Termux:API is needed
  for notifications; the hub still runs without it.
- Events are kept in `<STATE_DIR>/guard-events.json` (private, bounded to the
  last 50, with obvious secret patterns redacted).
- `sh scripts/termux_hub.sh --status` prints a `last event: ...` line with the
  last pause, resume, unavailable or update event and its age.
- The watchdog (`termux_watchpet.sh --check`) treats a pause marker as paused,
  not as a crash, even when the supervisor is gone, and does not raise a false
  "hub is down" alert or restart during a pause.
- Studio shows a guard banner by polling `GET /v1/offgrid/guard`: paused/
  unavailable reason, cooldown time, waiting queue count and last event. Use
  **Cancel** or `POST /v1/offgrid/chat/cancel` with the request id to cancel a
  queued or active chat.

The chat load guard lets only one chat run at a time, queues the rest in FIFO
order, and starts a cool-down after a heavy job. A full queue returns HTTP 429
with a readable message. Tune it with:

- `OFFGRID_CHAT_QUEUE_LIMIT` (default 8 waiting jobs)
- `OFFGRID_CHAT_COOLDOWN_SECONDS` (default 5 seconds after a heavy job)
- `OFFGRID_CHAT_HEAVY_SECONDS` (default 20 seconds counts as heavy)
- `OFFGRID_CHAT_QUEUE_TIMEOUT` (optional queue wait limit in seconds)

The guard protects the phone CPU and thermals; it does not make the phone a
real-time server. A cancelled active request stops sending its reply as soon as
the streaming loop checks the cancel flag; the local model call already in
progress may finish in the background. Guard events and queue state contain no
chat text.

## 9. Wake the PC peer on the private LAN

The PC can sleep instead of staying on all day. Save its wake-on-LAN MAC address
when adding or updating a peer:

```console
offgrid fleet add desk http://192.168.1.50:8776 --token <TOKEN> --mac aa:bb:cc:dd:ee:ff
offgrid fleet set-mac desk aa:bb:cc:dd:ee:ff
offgrid fleet wake desk
```

Accepted MAC forms include `aa:bb:cc:dd:ee:ff`, `aa-bb-cc-dd-ee-ff`,
`aabb.ccdd.eeff` and 12 bare hex digits. Broadcast, multicast and zero MACs are
refused. `offgrid fleet wake` sends the standard 102-byte magic packet over UDP
port 9 to the private LAN broadcast address (use `--json` for a token-free
result). It never resolves internet names or sends to a public IP.

On a sleeping PC, enable Wake-on-LAN in the BIOS/UEFI and operating system
network adapter settings. The hub's Studio peers panel adds a **Wake** button
when a peer has a saved MAC; click it, then wait for the peer to boot and answer
before sending a chat. A desktop that is fully powered off or whose adapter
drops standby power cannot be woken by a magic packet. Wake is for the local
private network only; never expose it to the internet.

## 10. Live peer reload and `fleet doctor`

The phone hub now reloads the fleet registry when another process adds,
removes or changes a peer, without restarting Studio. A peer that moves to a
new DHCP address is looked up by name with a short LAN discovery on failure,
and the saved URL is updated. Already running chat keeps working; the next chat
or status refresh sees the change. Disable the lookup with
`OFFGRID_FLEET_REDISCOVER=0` if you do not want it.

One command checks why the phone is not using the PC:

```console
offgrid fleet --fleet doctor
offgrid fleet --fleet doctor --no-chat
offgrid fleet --fleet doctor --json
```

Use `--fleet` so fleet is enabled for the run. Without it, the report shows that
fleet is off and exits non-zero. The doctor checks each registered peer for:

- a valid private LAN URL;
- reachability and a firewall hint (for example allow TCP 8776 on the PC's
  private network, or start `offgrid fleet serve`);
- the shared token (a 401/403 means token mismatch, without printing the token);
- an available model name on the peer;
- a small chat request ("Reply with OK") unless `--no-chat` is used.

The report is token-free. Exit status is 0 only when the checks pass. Fix the
first failed check and run it again; see
[TERMUX_HUB.md](TERMUX_HUB.md) for the fleet setup.

## 11. Read-only self-test and battery probe

Turn the manual phone checklist into one shareable report:

```console
python3 scripts/termux_selftest.py
python3 scripts/termux_selftest.py --json
sh scripts/termux_hub.sh --self-test
```

For the full manual proof on one real Android phone, follow
[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md). Begin with
`sh scripts/termux_real_check.sh` for a read-only summary; it writes no files
and changes no state.

The self-test never writes state, starts/stops services, sends notifications or
loads a model. It checks 11 things: Studio key and state permissions, the
listening port, the `/health` endpoint, the battery source and guard policy,
wake lock tools, notification tools, the boot hook, the watchpet job, model
configuration/health, registered peers, and the local voice helper. Each line
is `pass`, `warn`, `fail` or `skip` with a reason. It redacts keys, tokens,
cookies and chat text, so the report can be shared for help. Exit status is 0
when no check failed (warnings are allowed), 1 when a check failed, and 2 for
invalid arguments. HTTPS mode is detected from the saved hub mode or `--scheme
auto|http|https`; the local self-signed certificate is not verified for the
loopback health check.

Battery probe details:

```console
python3 scripts/termux_battery.py probe
python3 scripts/termux_battery.py probe --json
python3 scripts/termux_battery.py defaults --json
python3 scripts/termux_battery.py check
```

`defaults --json` is the shared source for guard defaults, guard rules and
state file/dir rules (guard thresholds, pause marker, mode files, key, session
file, stopped marker, boot hook). The hub and tests use the same values so the
docs, probe and launcher do not drift. If `termux-battery-status` is missing,
fails, times out or returns an unusable value and the `power_supply` files
supply the reading, `probe` and `check` print a clear
`termux-api fallback: ...` line (and include the reason in probe JSON) so a
silent Termux:API failure is visible. Probe exit status is unchanged: 0 allow
(or guard disabled), 10 would pause, 12 invalid policy or no battery reading
while the guard is enabled. `check` keeps its fields for shell use and writes
the fallback warning to stderr.

## What still needs the actual phone

Computer tests cover the helpers, HTTP routes and mocked local engines. These
items need a real Termux phone before you rely on them:

- install and transcribe/speak with the real Piper TTS and sherpa-onnx models,
  and check CPU, battery drain and audio routing;
- trust/compare the self-signed HTTPS certificate on the phone's browser and
  confirm microphone, screen wake lock and installable-page prompts;
- verify the wall PIN keypad and auto-lock overlay on the wall phone's browser,
  plus a real device lock screen;
- verify battery pause/resume/unavailable notifications and `--status` with a
  real battery and thermal sensor;
- verify `--backup` and `--restore` across two real phones, including Termux
  storage permission for the chosen backup folder;
- test Wake-on-LAN with the real PC adapter, BIOS/UEFI and router;
- test pairing, revoke, device labels and the shared chat panel across a phone
  and a laptop on the same Wi-Fi;
- run `offgrid fleet --fleet doctor` from the phone against the real PC,
  including a blocked firewall case and a wrong token;
- follow [REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md) on one real phone and
  record each pass, fail, blocked item and result.
