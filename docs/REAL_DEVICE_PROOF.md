# Real-device proof for the phone hub

Use this checklist to prove the OffGrid phone hub on **one real Android phone**
with **Termux from F-Droid**. It covers the things a computer cannot prove:
Android pairing and revocation, signed updates, the browser HTTPS warning and
secure context, local wake and speech audio, real battery pause/resume, and
encrypted backup and restore.

This is a manual proof record. Automated tests still run on every change.

## What is automated and what is manual

| Area | Automated on Linux | Automated on Windows | Needs the real phone |
| --- | --- | --- | --- |
| Pairing, revoke, sign-out-all | Yes, POSIX shell tests | Skipped | Yes, with a second device signing in |
| Signed update and rollback | Yes, real ZIP fixtures and a fake failing Studio | Skipped | Yes, with a signed release on the phone |
| Battery helper, guard rules, self-test | Yes, mocks and local HTTP | Partial; POSIX shell parts skipped | Yes, real sensor and Termux:API |
| Local voice helper and TTS | Yes, mocked helper and WAV checks | Partial; POSIX shell parts skipped | Yes, real audio and models |
| TLS certificate and secure context | Yes, certificate and HTTP route tests | Yes for pure Python parts | Yes, browser warning, fingerprint and microphone |
| Encrypted backup and restore | Yes, real files and passphrases | Yes | Yes, Termux shared storage and a second phone |

The full test job in `.github/workflows/tests.yml` runs
`python3 scripts/run_tests_parallel.py --jobs 4` on `ubuntu-22.04` and
`ubuntu-latest`. That runner discovers every `tests/test*.py` module, including
the phone hub modules: `test_termux_hub_pairing.py`,
`test_termux_hub_lifecycle.py`, `test_termux_update.py`,
`test_termux_wall.py`, `test_termux_repair.py`, `test_termux_battery.py`,
`test_termux_selftest.py`, `test_termux_voice.py`, and the related tests.

POSIX-only shell tests are marked with `unittest` skips such as
`@unittest.skipUnless(os.name == "posix", ...)` or `os.name != "nt"`. They run
on Linux and skip on Windows. No extra Linux job is added here: the Ubuntu
full-test job already runs them, and a second job would repeat slow work.

Windows cannot run the Termux POSIX shell tests. Windows also cannot prove
Android audio routing, battery or thermal sensors, Termux wake locks, browser
certificate trust on the phone, or the real Android process lifecycle. Those
items need the phone.

## Evidence rules

Keep the proof record in a private local folder or a private note, for example
`~/storage/downloads/offgrid-proof-YYYYMMDD/` on the phone. Do not add it to
this git repository.

Never record or share:

- the Studio access key, session cookies, pairing codes, or QR images;
- the backup passphrase, the backup file, or TLS private keys;
- chat text or personal notes from the phone.

The read-only check and `python3 scripts/termux_selftest.py --json` do not print
keys, tokens, cookies, or chat text. The pairing command prints a one-time code
once; do not record it. Read any output before you paste it into a report.

## Before you start

Record these facts first:

- phone make and model, Android version, and Termux version
  (`termux-info` shows Termux details);
- OffGrid version (`python3 -m offgrid --version`) and release ZIP SHA-256;
- the date and the person who did the proof;
- the Wi-Fi or hotspot name (not the password).

Then set up the phone as described in [TERMUX_HUB.md](TERMUX_HUB.md):

1. Install **Termux** from **F-Droid**. Do not use the Play Store build.
   Install **Termux:API** if you want guard notifications and the preferred
   battery source. Install **Termux:Boot** only if you want boot start.
2. Open Termux once, then allow shared storage and extract the portable ZIP:

   ```console
   termux-setup-storage
   cd ~/storage/downloads
   unzip offgrid-0.1.0-portable.zip
   cd offgrid-0.1.0
   sh scripts/termux_setup.sh
   ```

3. Keep Termux open and finish the starter model download in the setup page.
4. Start the hub and check its status:

   ```console
   sh scripts/termux_hub.sh
   sh scripts/termux_hub.sh --status
   ```

   Expected: the status says the hub process is running, health responds on
   `127.0.0.1:8099`, the key file is shown by path only, and the key mode is
   `0600`. A browser on another device on the same Wi-Fi can open the LAN URL
   and sign in with the key.

5. Run the read-only proof check:

   ```console
   sh scripts/termux_real_check.sh
   ```

   It only runs `termux_hub.sh --status`, `termux_selftest.py`, and
   `termux_battery.py probe`. It starts nothing, stops nothing, and writes no
   files. It prints a shareable summary with paths and health details, not keys
   or tokens. The self-test exits `0` when no check failed and `1` when a check
   failed. The battery probe exits `0` for allow, `10` when the guard would
   pause, and `12` when no usable battery reading or policy is available; `10`
   and `12` are readings, not script failures.

Record the output path and any `warn` or `fail` lines.

## 1. Pairing and revoke

On the phone, create a one-time code:

```console
sh scripts/termux_hub.sh --pair "Proof laptop"
```

Expected: one short-lived code, an expiry time, and a QR code when available.
Do not copy the code into the evidence file.

On the laptop, open the hub LAN URL, choose the pairing-code sign-in, enter the
code and the label `Proof laptop`, then sign in. Expected: the laptop opens the
hub without knowing the owner key. A second use of the same code is refused.

On the phone, list paired devices:

```console
sh scripts/termux_hub.sh --devices
```

Expected: `Proof laptop` is listed with a device ID, creation details, and no
token or code hash. Copy the ID, then revoke that device:

```console
sh scripts/termux_hub.sh --revoke <DEVICE_ID>
```

Expected: the laptop is signed out and must sign in again. The owner-key browser
session on another device stays signed in. Create another pairing code, revoke
all paired devices with `sh scripts/termux_hub.sh --revoke-all`, and confirm the
paired sessions end while the owner-key session still works.

Optional cleanup test: `sh scripts/termux_hub.sh --sign-out-all --yes` stops the
hub, revokes all paired devices and pending codes, and rotates the access key.
Start the hub again after this and confirm the old key no longer works. Record
whether this passed.

**Record:** pairing success, single-use refusal, device ID shown without secret,
revoked device signed out, other sessions kept, `--revoke-all` result.

## 2. Update and rollback behavior

Put a signed release ZIP and its two detached files in one folder, for example
`~/storage/downloads`:

- `offgrid-portable.zip`
- `offgrid-release.json`
- `offgrid-release.json.sig`

Record the current version, then run from the current OffGrid folder:

```console
python3 -m offgrid --version
sh scripts/termux_hub.sh --update ~/storage/downloads/offgrid-portable.zip
sh scripts/termux_hub.sh --status
```

Expected: the updater checks the release signature, the ZIP size and SHA-256,
and every install-manifest file before it stops the hub. It replaces app files,
keeps `$HOME/.offgrid`, `models`, logs, `config.json`, `MODEL.txt`, and other
user files, then starts the hub again. Status shows the new version and a
healthy Studio. The access key, chats, and learning/settings state are still
there. Record the before and after version and any error.

Then prove refusal with a modified copy. Keep the copied release files beside
the modified ZIP:

```console
mkdir -p ~/storage/downloads/offgrid-bad
cp ~/storage/downloads/offgrid-portable.zip \
   ~/storage/downloads/offgrid-release.json \
   ~/storage/downloads/offgrid-release.json.sig \
   ~/storage/downloads/offgrid-bad/
python3 - <<'PY'
from pathlib import Path

zip_path = Path.home() / "storage/downloads/offgrid-bad/offgrid-portable.zip"
data = bytearray(zip_path.read_bytes())
data[-1] ^= 1
zip_path.write_bytes(data)
PY
sh scripts/termux_hub.sh --update ~/storage/downloads/offgrid-bad/offgrid-portable.zip
sh scripts/termux_hub.sh --status
```

Expected: a non-zero exit, a readable refusal about the ZIP or release check,
and the hub was not stopped or changed. The old version still answers on
`/health`, and status still reports the old app and running process. Remove
`~/storage/downloads/offgrid-bad` afterwards.

Rollback **after the new hub fails its health check** is covered by the Linux
tests with a deliberately broken candidate. A real phone cannot trigger it with
a normal signed release. Record `not exercised` for that branch unless you have
a signed test build made to fail health; never edit a valid release to force it.
The bad-ZIP refusal above is the manual phone check for safe failure.

**Record:** signature and manifest check result, version before and after, state
and models kept, hub healthy after update, bad ZIP refused with no downtime,
rollback-after-failed-health marked automated-only or tested.

## 3. TLS fingerprint and secure context

Stop the hub before changing to HTTPS, then start it with local HTTPS:

```console
sh scripts/termux_hub.sh --stop
sh scripts/termux_hub.sh --https
sh scripts/termux_hub.sh --status
```

Expected: status shows an `https://` LAN address and that local HTTPS is on.
Studio prints a SHA-256 certificate fingerprint at startup. In the browser the
phone's private LAN address shows a certificate warning because the certificate
is self-signed. Open the certificate details and compare the SHA-256
fingerprint with the printed value. If `openssl` is installed, you can also
print it on the phone from the OffGrid folder:

```console
openssl x509 -in .offgrid/studio-tls/studio.crt -noout -fingerprint -sha256
```

Expected: all three fingerprints match. After you trust it for this private
network, the page opens over HTTPS. Check that features that need a secure
context can be offered in the phone browser (for example microphone or screen
wake lock prompts). Do not install or copy the private key; keep the certificate
and key under `.offgrid/studio-tls/` private. Do not forward the port from the
router.

The self-test reads the saved HTTPS mode automatically:

```console
python3 scripts/termux_selftest.py --scheme https
```

Record the fingerprint (not a secret), the browser warning result, and each
secure-context feature you observed. If the browser still blocks a feature,
record the exact message; do not claim the feature passed.

To return to plain HTTP for later starts, stop the hub, then start once with
`OFFGRID_HUB_HTTPS=0 sh scripts/termux_hub.sh`. The saved mode is then HTTP.
If the phone is already set up for HTTPS and you want to keep it, skip this.

**Record:** HTTPS mode, certificate fingerprint match, page load after warning,
microphone/wake-lock result, self-test HTTPS scheme result.

## 4. Local wake, talk, and spoken replies

The voice setup needs network once for packages and model files. After that,
speech work stays on the phone. Run:

```console
sh scripts/termux_voice_setup.sh --install --wake-model --tts-model
```

Expected: a private Python environment is created, the wake model and the
pinned Piper reply voice and lexicon are downloaded and checked. Local
speech-to-text does not download a transcription model. To test **Local talk**,
put a sherpa-onnx transducer model (`tokens.txt`, `encoder*.onnx`,
`decoder*.onnx`, `joiner*.onnx`) in the voice model folder shown by the setup
script, or record that Local talk is blocked for lack of that model.

Start and check the loopback helper:

```console
sh scripts/termux_voice.sh --start
sh scripts/termux_voice.sh --status
sh scripts/termux_voice.sh --check-tts
```

Expected: the helper answers on `127.0.0.1:8100`; status reports speech and
local reply speech ready when the Piper voice is installed. In Studio, open
**Voice**, tap **Local wake**, and say **"Hey OffGrid"**. Expected: the wake
phrase starts local push-to-talk/recording. Tap **Local talk**, speak one short
message, and confirm a spoken reply plays from local WAV audio when reply speech
is ready. If the local voice is not ready, record the visible fallback note and
whether browser speech was used. Put the phone in airplane mode after the
models are installed and repeat one local wake and one reply test. Record any
CPU delay, battery drain, heat, or audio routing issue. The self-test reports
the voice helper as `pass`, `warn`, `skip`, or `fail`.

**Record:** setup result and hashes checked, wake phrase result, Local talk
result (or blocked model), local WAV reply result, airplane-mode result, CPU and
audio notes.

## 5. Battery pause and resume

First check the real reading:

```console
python3 scripts/termux_battery.py probe
sh scripts/termux_hub.sh --status
```

Expected: the probe prints the chosen source, raw value, percentage,
temperature (or `not exposed`/`invalid`), charging state, health, policy, and
guard decision. Status shows the battery percentage, charging state,
temperature, and the last guard event. If Termux:API is missing or fails, a
`termux-api fallback:` line names the reason.

To prove pause and automatic resume without draining the battery deeply, stop
the hub, choose a pause threshold just above the current charge, and set the
resume threshold above the pause threshold. For example, if the phone is at
50%, use `60` and `65`; if it is at 70%, use `75` and `80`:

```console
sh scripts/termux_hub.sh --stop
OFFGRID_HUB_BATTERY_GUARD=1 \
OFFGRID_HUB_BATTERY_MIN=60 \
OFFGRID_HUB_BATTERY_RESUME=65 \
OFFGRID_HUB_BATTERY_INTERVAL=10 \
sh scripts/termux_hub.sh
```

(Replace `60` and `65` with values above the current charge and at least five
points apart.) Plug in the charger. Expected after the next guard check: Studio pauses (or does not start while the
battery is below the pause level), a Termux notification says **OffGrid paused**
when Termux:API is available, the wake lock is released, and
`sh scripts/termux_hub.sh --status` shows a `last event: paused ...` line.
`guard-events.json` in the private state folder records the reason. Keep charging until the battery reaches the resume
threshold. Expected: Studio starts again, a notification says **OffGrid
resumed**, status shows health and `last event: resumed ...`, and the browser
can open the hub again. If Android suspends Termux during the pause, start the
hub manually as documented and record that behavior. Check the pause marker is
gone and that no false crash alert appears.

For the default thresholds, a full test is: let the phone reach 20% or lower,
confirm the pause, then charge to 30% or higher and confirm the resume. Do not
drain the phone unattended. Do not heat the phone on purpose to test the thermal
pause; record the actual temperature sensor behavior if it happens naturally.

**Record:** probe exit code and shown source, thresholds used, pause result,
notification result, status `last event` lines, automatic resume result,
whether Android kept Termux alive, and any thermal result.

## 6. Encrypted backup and restore

Create a small test chat or note first so there is something to restore. Then
run on the phone:

```console
sh scripts/termux_hub.sh --backup ~/storage/downloads/offgrid-proof.ogbackup
python3 scripts/termux_backup.py list ~/storage/downloads/offgrid-proof.ogbackup
```

Both commands ask for a passphrase on a hidden prompt. Expected: one encrypted
`.ogbackup` file is created; listing verifies the file and prints the format,
creation time, file count, and sections (chats, memory, settings, peers, guides,
battery settings, and small hub state). The file does not include models,
runtimes, TLS private keys, the Studio access key, session cookies, or tokens.
Keep the passphrase and backup file private. Record only the file size, list
sections, and result.

Change the test chat or note so you can see the restore effect, then restore.
With a second phone, install the same OffGrid version first and copy the backup
across. On the restore phone:

```console
sh scripts/termux_hub.sh --restore ~/storage/downloads/offgrid-proof.ogbackup
sh scripts/termux_hub.sh --status
```

Expected: a running hub stops, the restore checks the passphrase, integrity
check, manifest, and every archive path before writing, and any replaced files
are saved in a timestamped backup folder. The hub starts again if it was
running before. The test chat/note, settings and memory are back; models are
not in the backup and must be downloaded again if needed. A wrong passphrase or
a changed backup must be refused before any files are written. Record whether
the proof used two phones or the same phone, and whether `--replace` saved
previous files as expected. Delete the proof backup or store it privately; do
not attach it to a report.

**Record:** backup file result, list result, restore result, data seen after
restore, wrong-passphrase or modified-file refusal result, model re-download
note, and whether previous files were saved.

## 7. Final read-only check and evidence record

After the tests, start the hub in the mode you want to keep and run:

```console
sh scripts/termux_real_check.sh
sh scripts/termux_hub.sh --status
```

Copy the output into the private proof folder. Review it before sharing. Then
fill in this table:

| Field | Result |
| --- | --- |
| Device, Android, Termux version | |
| OffGrid version and release ZIP SHA-256 | |
| Date and tester | |
| Setup, hub status, self-test | pass / fail / notes |
| Pairing, revoke, revoke-all | pass / fail / notes |
| Signed update and bad-ZIP refusal | pass / fail / notes |
| Rollback after failed health | tested / automated-only / not run |
| HTTPS fingerprint and secure context | pass / fail / notes |
| Local wake and Local talk | pass / fail / blocked / notes |
| Local spoken reply and airplane mode | pass / fail / notes |
| Battery pause and automatic resume | pass / fail / notes |
| Thermal pause (if seen) | observed / not tested / notes |
| Backup and restore | pass / fail / notes |
| Private evidence path | |

Leave the proof as passed only for items you saw work on the phone. Mark other
items `not exercised` or `blocked` with the reason. One phone and one Android
version do not prove every phone, carrier network, or Android battery manager.

## Private LAN phone-hub test record - December 29, 2026

This is a workspace-side test record. It is not a finished phone proof. The
hub answered on the private LAN, but this workspace could not sign in to it
and had no ADB connection. Signed-in and on-device checks are marked blocked
below. Do not read this section as proof of chat, battery, heat, or offline
use on the phone. A real-phone run with ADB later on December 29 local time is
recorded below in `Real phone-hub test record - December 29, 2026 (local
evening, with ADB)`; it replaces the blocked rows.

### Test setup

- Laptop address: `192.168.1.110` on Wi-Fi (private `192.168.1.0/24`).
- Phone hub address: `192.168.1.216`, TCP port `8099` (`Server: OffGrid`).
- Time of the LAN probes: 01:20 to 01:24 UTC, December 29, 2026
  (18:20 to 18:24, December 28, 2026 local time).
- ADB: `adb devices -l` showed no device over USB. `adb connect` to
  `192.168.1.216` on ports `5555`, `5556`, `5557`, and `37001` was refused.
  Windows USB device list showed no Android or DOOGEE device. Wireless
  debugging was enabled on the phone later. At 01:50 to 01:53 UTC on
  December 29, a full TCP scan of `192.168.1.216` again found only port
  `8099`, and mDNS queries for `_adb-tls-connect._tcp` and
  `_adb-tls-pairing._tcp` got no answer. No ADB port was reachable from the
  laptop.
- Hub access key: not present on the laptop. The key is only at
  `$HOME/.offgrid/termux-hub/studio-key` on the phone.

### Results that were seen on the real phone hub

| Check | Result | Exact evidence |
| --- | --- | --- |
| Hub reachable on the LAN | pass | `GET http://192.168.1.216:8099/health` returned `200` with `{"status": "ok", "app": "OffGrid Studio"}`. |
| Only the hub port is open | pass | A full TCP scan of ports `1-65535` on `192.168.1.216` found only `8099` open. No ADB or SSH port answered. |
| Sign-in is required | pass | `GET /` returned `302` to `/login`. `GET /login` returned `200`. `GET /v1/offgrid/status`, `/index.html`, `/offgrid.js`, `/offgrid-hub.js`, and `/control/index.html` returned `401` (`login required` or the access-key error). |
| Wrong key is refused in plain words | pass | `POST /v1/offgrid/session` with a wrong key returned `401` and `{"error": {"message": "access key was not accepted", ...}}`. |
| Security headers are present | pass | Responses had `X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'`, `Cross-Origin-Resource-Policy: same-origin`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`. No `Access-Control-Allow-Origin` header was seen on those responses. The `OPTIONS` probe was itself blocked, so this does not prove CORS behavior for allowed requests. |
| Brute-force protection works | pass | Eight unauthorized responses from `192.168.1.110` in five minutes caused a `429` block for that laptop address with `Retry-After: 899` (15 minutes). This was caused by the test probes. The block clears by itself, or the owner can clear it. |
| Command Center on the LAN | not available by design | `offgrid command --host 0.0.0.0` refuses with `cannot start Command Center on 0.0.0.0:8098: the Command Center only binds to a loopback address`. The LAN page is OffGrid Studio, not the Command Center. |
| Plain-language blocked message | fail, fixed in source | The running phone returned the raw text `Request blocked by the OffGrid immune system.` with no wait time. The source now returns `This device sent too many requests or failed sign-ins. Access is blocked for 15 minutes. Wait, then try again.` The phone needs an update to use the new text. |

### Checks that stayed blocked in this workspace

| Check | Status | Reason |
| --- | --- | --- |
| Studio page on a phone or laptop screen, mobile layout | blocked on phone | Needs a signed-in session key or a pairing code from the phone. |
| Wall lock and quick PIN | blocked on phone | The control exists under Studio **Hub -> Wall lock**, but the page needs sign-in. |
| Home-screen shortcut for Studio | locally verified only | Headless Chrome reports no installability errors on loopback after the manifest and PNG icon fix. Install on the real phone browser was not tested. |
| Field page offline reload | blocked on phone | The Field page service worker needs HTTPS or localhost. With the default open LAN HTTP pairing URL it cannot cache the page for offline reload. This is separate from the Studio hub WAN test. |
| Field mode on the Studio LAN page | not present there | Field mode is in the local Command Center (loopback) and in the optional Phone page at `/phone/field/` (its own pairing code, when phone access is started). Neither was started or tested here. |
| Qwen status answer, latency, tokens/second, RAM, temperature, battery | blocked on phone | Needs the hub key and on-device access. No reading was taken, so this record has no measured chat numbers. |
| Internet pulled, LAN kept up, hub and companion still work | blocked on phone | No ADB or Termux console access from this workspace, and the router was not changed. |
| Leaving-Home and nightly report | not present | No such feature was found in this build's commands, code, or docs. Other local alert tools exist (for example battery-watch and the hub battery guard), but they were not tested on the phone. |
| Public exposure and router port forwarding | not checked | Router settings were not opened. Confirm that no rule forwards port `8099` or any other hub port from the internet. |

### Local check only (not the phone)

`node scripts/control_browser_check.mjs` ran on this laptop with a temporary
loopback Command Center and headless Edge or Chrome, and printed
`CONTROL_BROWSER_CHECK_OK`. It checks the main sections, a narrow phone
viewport, and the Field large-text layout. This is a local fixture, not the
phone hub and not a real phone screen.

A search of `offgrid/web` found no `http://` or `https://` asset URLs. This
supports the offline design, but it does not prove the phone works with the
internet pulled.

Headless Edge or Chrome, signed in to a local loopback Studio, reported the
Studio page was **not installable** before the December 29 fix:
`manifest-parsing-or-network-error`, `start-url-not-valid`,
`manifest-missing-name-or-short-name`, `manifest-display-not-supported`,
`manifest-missing-suitable-icon` and `no-acceptable-icon`. The manifest was
returned `401` without a session cookie, was sent as
`application/octet-stream`, and listed only an SVG icon. After the fix, the
same check returned `installabilityErrors: []`. This is a local loopback
check with a desktop browser, not the phone browser or a real home-screen
shortcut.

### Finish these checks on the phone and laptop

Run these in Termux, in the same OffGrid folder that runs the hub. The first
command clears the test block on the laptop if it is still active.

```console
python3 -m offgrid security sentinel --unblock 192.168.1.110
sh scripts/termux_hub.sh --status
sh scripts/termux_hub.sh --pair "LAN test laptop"
python3 scripts/termux_battery.py probe
python3 scripts/termux_bench.py --json
```

Do not paste the hub key into a chat, a URL, or a public note. A one-time
pairing code is safer for the laptop. If the key is needed, read it on the
phone with `cat "$HOME/.offgrid/termux-hub/studio-key"` and type it only into
the Studio sign-in page.

On the laptop, open the LAN page in a browser:

```text
http://192.168.1.216:8099
```

Then do these checks and write down the exact result of each one:

1. Sign in with the pairing code or the phone key. Confirm that the Studio
   page loads from the laptop on the LAN.
2. Use a phone-size browser window or a phone. Check that the chat, badge, and
   Hub controls fit the screen and can be tapped.
3. Open **Hub -> Wall lock**. Set a 4 to 8 digit PIN, choose **Lock now**,
   reload the page, refuse a wrong PIN, then unlock with the right PIN.
4. Ask the Studio chat: `In two short sentences, what is the OffGrid hub
   status? Use only facts you can see.` Record the reply, the wall time, and
   the numbers from `python3 scripts/termux_bench.py --json` (hub and model
   RSS, battery percent, battery temperature, CPU temperature, chat latency).
   For tokens per second, record the completion token count and the time from
   the reply, or read the model server log. Label end-to-end time separately
   from generation speed.
5. Keep the router powered and its Wi-Fi on. Pull only the internet cable
   (WAN or ONT) from the router, or turn off internet in the router. On the
   phone, turn mobile data off and leave Wi-Fi on. Do **not** use Airplane
   Mode for this test: it turns Wi-Fi off and removes the phone from the LAN,
   so the laptop cannot reach the hub. On the phone browser, open
   `http://127.0.0.1:8099` to confirm the hub still works on the phone. On the
   laptop, confirm that `curl -m 5 https://example.com` fails while
   `curl http://192.168.1.216:8099/health` still returns `200`. Reload Studio
   and ask one status question again. If the phone drops Wi-Fi or says the
   network has no internet, choose the stay-connected option for that Wi-Fi
   and turn off any auto-switch to mobile data, then reload. Restore the
   router internet and mobile data when finished. Do not turn off the router
   power or Wi-Fi, and do not change the Wi-Fi password.
6. Open the router settings and confirm that no port-forward, DMZ, or tunnel
   rule exposes port `8099` or the phone to the internet. Keep the hub on the
   trusted Wi-Fi or the phone hotspot only.

Mark each item pass, fail, or blocked with the exact output. Do not mark an
item pass without seeing it work on the real phone and laptop.

## Real phone-hub test record - December 29, 2026 (local evening, with ADB)

This run used the real phone over USB ADB and replaces the rows marked
`blocked on phone` in the earlier workspace-side record. Local time is MST
(UTC-7); the run was 17:00 to 18:15 on December 29, 2026.

### Test setup

- Phone: DOOGEE S41 Max (`S41_Max`, product `M21TU`), Android 14 (SDK 34).
  `adb devices -l` showed it as `device product:M21TU model:S41_Max device:M21TU`.
- Laptop `192.168.1.110` and phone `192.168.1.216` were on the same private
  `192.168.1.0/24` Wi-Fi. No port forwarding was added.
- Code: branch `freebuff/phone-hub-llm-hardware-test` based on `acf55cc`,
  synced to `$HOME/offgrid-0.1.0` on the phone after a backup of the old phone
  code. Termux UID `u0_a228` (`10228`).
- Model: `Qwen3.5-2B-Q4_K_M.gguf`, 1,270,808,032 bytes, SHA-256
  `0bfe35afc9f05b7fac3fa04925e051ac7939a42a8a17ea11afc99701bea826cc`.
  `llama-server` started with
  `-m .../Qwen3.5-2B-Q4_K_M.gguf --host 127.0.0.1 --port 8089 -c 2048 --jinja --reasoning off`.
- Hub started in Termux with `OFFGRID_CONTEXT=2048 sh scripts/termux_hub.sh`.
  Studio listened on `0.0.0.0:8099`, the model on `127.0.0.1:8089`, and the
  voice helper on `127.0.0.1:8100`.
- Pairing: a one-time code from `termux_pair.py create --json` paired the
  laptop as "LAN test laptop". The session cookie stayed valid after two hub
  restarts. `GET /` returned `200` with title `OffGrid Studio`.

### Failures found and fixed

| Failure | Seen before the fix | Fix | Seen after the fix |
| --- | --- | --- | --- |
| Hub started Qwen3.5-2B without `--reasoning off` | `Reply with the single word: ready.` produced 2,048 tokens (341 prompt + 1,707 output; prompt eval 31.32 s at 10.89 tokens/s, eval 479.26 s at 3.56 tokens/s, total 510.58 s, `truncated=1`). Studio showed `The AI returned no text. Check the model server and try again.` | `scripts/termux_hub.sh` defaults `OFFGRID_REASONING=off`. `launch/offgrid.sh` passes `--reasoning <value>` only when the engine `--help` lists the flag. | `ps` showed `--reasoning off` in the live command line. The same short reply returned `ready.` in 32.613 s (prompt eval 31.69 s / 343 tokens, eval 0.48 s / 3 tokens, total 32.17 s). |
| Studio ignored the request `max_tokens` | A request with `max_tokens: 24` generated up to the 2,048-token default. | `StudioChatRunner` and the Studio handler honor `max_tokens` for the chat-only runner, clamped to the hub limit; invalid or zero values return HTTP 400. | `Count from 1 to 100...` with `max_tokens: 12` took 11.154 s and returned `1\n2\n3\n4\n5\n6` with 12 completion tokens. The sustained run stopped at its 1,024-token limit. |
| Benchmark sent the wrong model name | `python3 scripts/termux_bench.py --json` returned HTTP 400: no model named `local` is configured. | `scripts/termux_bench.py` sends model `offgrid`. | `ok: true`, chat latency 3,987.3 ms, reply `ready.`; available RAM 2,631.8 MiB of 5,750.4 MiB, model RSS 2,156.4 MiB, Studio 61.9 MiB, supervisor 5.3 MiB; battery 95% `CHARGING PLUGGED_USB` 9.9 °C `GOOD`; `cpu_temperature_c: null`. |
| Scheduled watchdog job was stale on the phone | Android JobScheduler job 8099 (`com.termux.api`) ran `watchdog-job.sh`, which called `scripts/termux_watchdog.sh`, a script name that is not in the synced code. `termux_watchpet.sh --status` said `not installed`. | Ran `sh scripts/termux_watchpet.sh --install` on the phone. | Job 8099 now runs `watchpet-job.sh` calling `scripts/termux_watchpet.sh --check`; `--status` reports installed. |

### Sustained run (first chat after a clean hub restart)

Prompt: `Write a detailed 1200-word guide on how to prepare a home for a week without electricity. Cover water, food, lights, heat, medicine, and communication. Use plain words and short paragraphs.`
Request: `max_tokens: 1024`, `temperature: 0`, non-streaming. ADB sampled
`/proc/meminfo`, battery, thermalservice, `/proc/loadavg`, and `dumpsys meminfo`
every ~10 s: 2 samples before the chat, 29 during it, and 2 after it (up to
13 s after).

| Measure | Result |
| --- | --- |
| End-to-end time (laptop HTTP) | 348.732 s, HTTP 200 |
| Server total time (`llama.log`) | 348.381 s for 1,402 tokens |
| Prompt processing | 378 tokens in 35.981 s: 95.19 ms/token, 10.51 tokens/s |
| Generation | 1,024 tokens in 312.399 s: 305.38 ms/token, 3.27 tokens/s |
| Reply | 4,544 characters, stopped at the 1,024-token limit, so the 1,200-word guide is incomplete. It began `You are OffGrid. I will guide you ...` |
| RAM available | 2,529.8 to 2,697.0 MiB of 5,750.4 MiB total; lowest after the chat |
| Swap in use | 954.3 MiB before, 980.6 MiB peak (`SwapFree` 2,673,568 to 2,646,688 KiB) |
| Process memory | `llama-server` RSS 2,039.0 to 2,113.9 MiB (PSS peak 2,110.9 MiB); Studio RSS 52.2 to 53.9 MiB; supervisor ~5.2 MiB |
| Heat (thermal service) | Skin 13 to 32 °C (max 32.3); SoC 13 to 49 °C (max 49.7); GPU 11 to 39 °C (max 39.6); battery 9 to 13 °C. Thermal status stayed `0` (no throttling). At 13 s after the chat: skin 29, SoC 27, GPU 25 °C. The phone started cold (battery 9.8 °C). |
| Battery | 95% to 94%; charge counter 1,301,802 to 1,236,792 µAh = −65.01 mAh over 377.2 s (~620 mA average net drain) while plugged into USB and reporting `CHARGING`. The charger did not keep up with the load. |
| Load average (1 min) | 10.7 to 18.9 on 8 threads |

### Offline / local-only test

The router was not touched: there is no router login from this workspace, and
turning off laptop Wi-Fi would cut the remote control session. Isolation was
done on the phone: `adb shell svc data disable`, `settings put global
private_dns_mode hostname`, `settings put global private_dns_specifier
offgrid-offline.invalid`, and Wi-Fi stayed on. The phone had no cellular
service before or after (`mDataRegState=OUT_OF_SERVICE`). Router WAN state and
port-forwarding rules were not checked.

| Check | Result | Exact evidence |
| --- | --- | --- |
| Phone internet by name is down | pass | `adb shell ping -c 1 -W 2 example.com` printed `ping: unknown host example.com`. In Termux, `socket.getaddrinfo("example.com", 443)` raised `gaierror: [Errno 7] No address associated with hostname`; `https://example.com` failed in 8.47 s with the same error. |
| Phone LAN and loopback still work | pass | `ping 192.168.1.216`: 1 packet, 0% loss, 0.148 ms. Termux: `http://192.168.1.216:8099/health` HTTP 200 in 0.01 s; `http://127.0.0.1:8099/health` HTTP 200 in 0.05 s. |
| Studio loads on the laptop | pass | `GET /health` 200; `GET /` 200 (19,473 bytes, title `OffGrid Studio`); all 9 page assets 200 (`bundle.js` 5,529,687 bytes; `bundle.css` 504,650; `offgrid-hub.js` 87,088; `offgrid-hub.css` 12,887; `offgrid.min.css` 31,643; `offgrid-voice.js` 44,651; `offgrid-wall.css` 239; `offgrid.webmanifest` 753; `icon-192.png` 958). |
| Local model chat works offline | pass | `Name the first thing a home needs when the power goes out. Answer in one short sentence.` with `max_tokens: 24` returned HTTP 200 in 5.322 s with reply `Water.` (1,450 prompt tokens, 3 completion tokens; prompt cache made it fast). |
| Alert and restart work offline | pass | Killed supervisor `9532`, Studio `9714`, and model `9747` with `kill -9` at 18:07:54. `termux_hub.sh --status-code` returned 1. `OFFGRID_CONTEXT=2048 sh scripts/termux_watchpet.sh --check` exited 0 in 24 s. New processes `15650` / `15868` / `15901`; the new model command kept `-c 2048 --jinja --reasoning off`. Notification: title `OffGrid hub is back`, text `The hub was down and is running again on port 8099.` `watchpet-last` showed `status=restarted`. Health returned 200, the paired cookie still worked (`GET /` 200), and history was kept. |
| Chat after the offline restart | pass | `Name two ways to keep food cold without power. Reply in one short sentence.` with `max_tokens: 24` returned HTTP 200 in 37.911 s with reply `Use airtight containers and a cooler with ice packs to keep food cold without power.` (351 prompt tokens, 19 completion tokens). |
| Settings restored | pass | `settings delete global private_dns_mode` and `... private_dns_specifier` returned both values to `null`; `svc data enable`. `adb shell ping -c 1 -W 3 example.com` received 1 packet in 61.2 ms. Termux: DNS resolved `example.com` and `https://example.com` returned HTTP 200 in 0.37 s. |

### Data that leaves the LAN

`/proc/net/tcp` and `/proc/net/tcp6` were read from ADB during the sustained
run and during the offline chat after the restart.

| Check | Result | Exact evidence |
| --- | --- | --- |
| Hub process uses only LAN and loopback | pass | UID `10228` (Termux) sockets were `LISTEN 0.0.0.0:8099` (Studio), `LISTEN 127.0.0.1:8089` (model), `LISTEN 127.0.0.1:8100` (voice helper), `ESTAB 192.168.1.216:8099 <-> 192.168.1.110:<port>` (laptop), and `ESTAB 127.0.0.1:<port> <-> 127.0.0.1:8089` (Studio to model). No socket of UID `10228` had a remote address outside loopback or `192.168.1.0/24` in any snapshot. |
| Page and asset references | pass (checked files) | `index.html` loads only relative assets; all 9 assets in the table above came from `192.168.1.216:8099`. In `index.html` and `offgrid-hub.js`, the only `http://` strings were the placeholder values `http://127.0.0.1:8080/v1` and `http://homeassistant.local:8123`, plus the SVG namespace `http://www.w3.org/2000/svg`. `bundle.js` (5.5 MB) does contain external URL strings inside embedded data (for example `w3.org` namespaces, `highlight.js` GitHub links, and `ajv` data URLs on `raw.githubusercontent.com`); no external socket from UID `10228` was seen. |
| Other apps on the phone | note | The Android system and other apps (UID `0`, `10141`, `10142`, `10144`) still had non-LAN sockets such as Google endpoints on port 443. They do not belong to OffGrid. Phone-side DNS isolation does not block apps that use direct IP addresses. |
| Command Center on the LAN | not available by design | On the laptop, `python -m offgrid command --host 0.0.0.0 --port 18098 --no-open` printed `cannot start Command Center on 0.0.0.0:18098: the Command Center only binds to a loopback address`. The LAN page is OffGrid Studio, tested above. |
| Field page on the LAN hub | not served | `GET /phone/field/` returned `200` with the same 19,473-byte Studio page as `/` (single-page fallback), not a Field page. The earlier Field offline-reload limit stands: its service worker needs HTTPS or localhost. |
| Router port forwarding | not checked | No router login was used. Confirm on the router that no rule forwards port `8099` or any other hub port from the internet. |

### Limits of this record

- One phone, one Android build, and one 2 GB model. Other phones, Android
  versions, and models were not tested.
- The phone started cold (battery 9.8 °C). Heat values in a warm room would be
  higher.
- The phone was charging over USB during the test. The battery figure is net
  drain while charging, not battery-only run time.
- The offline test breaks internet by name on the phone (no mobile data, dead
  Private DNS). It is not a router WAN disconnect.
- Model quality: the sustained reply hit the 1,024-token limit and began
  `You are OffGrid.`. In an earlier attempt, with test turns still in Studio's
  in-memory chat history, the same guide prompt returned `ready.`; raw
  `llama-server` and the fresh hub answered the guide correctly. The post-run
  `termux_bench.py` timed out at its 30 s limit because the next request
  re-evaluated the saved 1,024-token reply (1,046 tokens at 10.90 tokens/s =
  95.96 s); the model finished that request and saved `ready`.
- Command Center was not run offline on the phone. It is a loopback-only tool
  on the computer; the LAN UI is Studio.
- Studio was fetched from the laptop with HTTP requests (curl), not rendered in
  a browser. Page layout and browser console errors were not checked in this
  run.
- The earlier local line "A search of `offgrid/web` found no `http://` or
  `https://` asset URLs" is too broad: `bundle.js` contains such strings in
  embedded data. This run checked `index.html` and `offgrid-hub.js` references
  and the hub sockets.
